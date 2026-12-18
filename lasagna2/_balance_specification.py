"""Private M002-D independent checks, without resolution or plan repair.

Successful checks return None (preliminary validation returns ValidatedInput).
They never construct VerifiedArtifact, VerificationEvidence or serialized artifacts.
RejectedPlan.stage distinguishes configuration/input rejection from rejection
of this plan only; constraint.* codes identify hard constraint violations.

Ordering: preliminary configuration, plan envelope, segment order and field
order, caller partition, mandatory then prohibited boundaries in request order.
Final checks report fidelity before complete size. Structural errors use the
existing ContractError diagnostics. Unexpected implementation errors become
EvaluationFailure at each check's boundary, never ordinary infeasibility.
"""

from __future__ import annotations

import json
import math
import struct
import sys
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from functools import wraps
from typing import ParamSpec, TypeVar

from . import _balance_contracts as bc
from . import core
from ._balance_policy import ResolvedPolicy

_P = ParamSpec("_P")
_R = TypeVar("_R")


def _evaluation_boundary(
    function: Callable[_P, _R],
) -> Callable[_P, _R | bc.EvaluationFailure]:
    """Keep unexpected implementation failures distinct from rejected plans."""

    @wraps(function)
    def checked(*args: _P.args, **kwargs: _P.kwargs) -> _R | bc.EvaluationFailure:
        try:
            return function(*args, **kwargs)
        except (
            Exception
        ) as exc:  # noqa: BLE001 - explicit internal-failure result boundary
            return bc.EvaluationFailure(
                function.__name__,
                "internal_evaluation_failure",
                f"unexpected {type(exc).__name__} during constraint evaluation: {exc}",
            )

    return checked


@dataclass(frozen=True, slots=True)
class ValidatedInput:
    """Immutable original values and V2 context metadata, without normalization."""

    samples: tuple[float, ...]
    dt: float = 1.0
    t0: str = "1970-01-01T00:00:00Z"
    unit: str = "unknown"

    def __post_init__(self) -> None:
        bc._tuple(self.samples, "input.samples")
        bc._integer(len(self.samples), "input.sample_count", 1, bc.MAX_POINTS)
        for index, value in enumerate(self.samples):
            bc._real(value, f"input.samples[{index}]")
        bc._real(self.dt, "input.dt", positive=True)
        for name in ("t0", "unit"):
            value = getattr(self, name)
            path = f"input.{name}"
            bc._text(value, path)
            try:
                encoded = value.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise bc.ContractError(
                    "metadata_encoding", path, "expected UTF-8 text"
                ) from exc
            if len(encoded) > core.MAX_CONTEXT_BYTES:
                raise bc.ContractError(
                    "metadata_size", path, "V2 context field is too large"
                )
        context = json.dumps(
            {"sampling": {"dt": self.dt, "t0": self.t0}, "unit": self.unit},
            separators=(",", ":"),
        ).encode("utf-8")
        if len(context) > core.MAX_CONTEXT_BYTES:
            raise bc.ContractError(
                "metadata_size", "input.context", "V2 context is too large"
            )


def _result(violations: list[bc.ConstraintViolation]) -> bc.RejectedPlan | None:
    if violations:
        return bc.RejectedPlan(bc.RejectionStage.PLAN, tuple(violations))
    return None


def _configuration(
    source: ValidatedInput, policy: ResolvedPolicy
) -> bc.RejectedPlan | None:
    """Check input-dependent configuration without resolving/changing policy."""
    try:
        bc._record(source, ValidatedInput, "input")
        bc._record(policy, ResolvedPolicy, "policy")
    except bc.ContractError as exc:
        return bc.RejectedPlan(bc.RejectionStage.CONFIGURATION, exc.violations)
    violations = []
    count = len(source.samples)
    for name in ("mandatory_boundaries", "prohibited_boundaries"):
        for index, boundary in enumerate(getattr(policy.effective, name)):
            if not 1 <= boundary < count:
                violations.append(
                    bc.ConstraintViolation(
                        "boundary_bounds",
                        f"policy.{name}[{index}]",
                        f"expected a segment start in 1..{count - 1}",
                    )
                )
    partition = policy.effective.explicit_partition
    if partition is not None and partition[-1].end_idx + 1 != count:
        violations.append(
            bc.ConstraintViolation(
                "partition_coverage",
                "policy.explicit_partition",
                f"caller partition must cover exactly {count} samples",
            )
        )
    if violations:
        return bc.RejectedPlan(bc.RejectionStage.CONFIGURATION, tuple(violations))
    return None


@_evaluation_boundary
def check_preliminary(
    samples: list[float] | tuple[float, ...],
    policy: ResolvedPolicy,
    *,
    dt: float = 1.0,
    t0: str = "1970-01-01T00:00:00Z",
    unit: str = "unknown",
) -> ValidatedInput | bc.RejectedPlan | bc.EvaluationFailure:
    """Validate and snapshot original values, metadata and known-N constraints.

    Only built-in lists/tuples are accepted; arbitrary iterators are not run.
    Runtime/resource enforcement beyond V2 structural ceilings is unavailable.
    """
    try:
        if type(samples) not in (list, tuple):
            raise bc.ContractError(
                "sample_container", "input.samples", "expected list or tuple"
            )
        source = ValidatedInput(tuple(samples), dt, t0, unit)
    except bc.ContractError as exc:
        return bc.RejectedPlan(bc.RejectionStage.CONFIGURATION, exc.violations)
    rejection = _configuration(source, policy)
    return source if rejection is None else rejection


@_evaluation_boundary
def check_requested_plan(
    source: ValidatedInput,
    policy: ResolvedPolicy,
    plan: bc.RequestedPlan,
    *,
    segmentation: str = "explicit",
) -> bc.RejectedPlan | bc.EvaluationFailure | None:
    """Check an actual explicit partition, with a declared proposal strategy.

    Fixed lengths are checked against the fixed control. Adaptive length
    controls are checked, but neither MSE nor this strategy label attests how
    the partition was proposed. No proposal algorithm is executed here.
    """
    rejection = _configuration(source, policy)
    if rejection is not None:
        return rejection
    try:
        bc._record(plan, bc.RequestedPlan, "plan")
    except bc.ContractError as exc:
        return bc.RejectedPlan(bc.RejectionStage.PLAN, exc.violations)
    effective = policy.effective
    violations = []

    def add(code: str, path: str, message: str) -> None:
        violations.append(bc.ConstraintViolation(code, path, message))

    if plan.sample_count != len(source.samples):
        add(
            "sample_count", "plan.sample_count", "plan count must match validated input"
        )
    segmentation_permitted = (
        type(segmentation) is str and segmentation in effective.segmentation_strategies
    )
    if not segmentation_permitted:
        add(
            "segmentation_permission",
            "plan.segmentation",
            "proposal strategy is not permitted",
        )
    if plan.codec not in effective.codecs:
        add("codec_permission", "plan.codec", "global residual codec is not permitted")
    if len(plan.segments) > effective.max_segments:
        add(
            "constraint.max_segments",
            "plan.segments",
            f"maximum is {effective.max_segments}",
        )
    for index, segment in enumerate(plan.segments):
        path = f"plan.segments[{index}]"
        length = segment.span.sample_count
        final = index == len(plan.segments) - 1
        short_allowed = final and effective.allow_short_final_segment
        if segment.predictor not in effective.predictors:
            add(
                "predictor_permission",
                f"{path}.predictor",
                "predictor is not permitted",
            )
        if segment.requested_q not in policy.requested.quantization_steps:
            add(
                "q_permission",
                f"{path}.requested_q",
                "requested Q is not explicitly permitted",
            )
        if length < effective.min_segment_length and not short_allowed:
            add(
                "constraint.min_segment_length",
                f"{path}.span",
                f"minimum is {effective.min_segment_length}",
            )
        if length > effective.max_segment_length:
            add(
                "constraint.max_segment_length",
                f"{path}.span",
                f"maximum is {effective.max_segment_length}",
            )
        if segmentation_permitted and segmentation == "v2-fixed":
            expected = min(
                effective.fixed_segment_length,
                plan.sample_count - segment.span.start_idx,
            )
            if length != expected:
                add(
                    "fixed_control",
                    f"{path}.span",
                    f"fixed control requires length {expected}",
                )
            if length < effective.fixed_segment_length and not short_allowed:
                add(
                    "constraint.short_final_segment",
                    f"{path}.span",
                    "short fixed tail requires explicit permission",
                )
        if segmentation_permitted and segmentation == "v2-adaptive":
            if length < effective.adaptive_min_length and not short_allowed:
                add(
                    "constraint.adaptive_min_length",
                    f"{path}.span",
                    f"adaptive minimum is {effective.adaptive_min_length}",
                )
            if length > effective.adaptive_max_length:
                add(
                    "constraint.adaptive_max_length",
                    f"{path}.span",
                    f"adaptive maximum is {effective.adaptive_max_length}",
                )
    spans = tuple(segment.span for segment in plan.segments)
    if (
        effective.explicit_partition is not None
        and spans != effective.explicit_partition
    ):
        add(
            "constraint.explicit_partition",
            "plan.segments",
            "plan must retain the caller partition",
        )
    boundaries = {span.start_idx for span in spans[1:]}
    for boundary in effective.mandatory_boundaries:
        if boundary not in boundaries:
            add(
                "constraint.mandatory_boundary",
                "plan.boundaries",
                f"missing required boundary {boundary}",
            )
    for boundary in effective.prohibited_boundaries:
        if boundary in boundaries:
            add(
                "constraint.prohibited_boundary",
                "plan.boundaries",
                f"prohibited boundary {boundary} is present",
            )
    return _result(violations)


def _binary32(value: float, path: str, *, positive: bool = False) -> float:
    """Independent reference for the frozen V2 metadata conversion."""
    bc._real(value, path, positive=positive)
    try:
        result = struct.unpack("<f", struct.pack("<f", value))[0]
    except (OverflowError, struct.error) as exc:
        raise bc.ContractError(
            "unrepresentable", path, "expected finite V2 binary32 metadata"
        ) from exc
    bc._real(result, path, positive=positive)
    return result


def _same_numeric(actual: float, expected: float) -> bool:
    # Equality must preserve the sign of wire zero, including inactive fields.
    return struct.pack("<d", actual) == struct.pack("<d", expected)


def _check_segment(
    source: ValidatedInput,
    segment: bc.ResolvedSegment,
    index: int,
) -> list[bc.ConstraintViolation]:
    violations = []
    path = f"explicit.segments[{index}]"
    try:
        expected_q = _binary32(
            segment.requested.requested_q, f"{path}.requested_q", positive=True
        )
        if not _same_numeric(segment.represented_q, expected_q):
            violations.append(
                bc.ConstraintViolation(
                    "represented_q_mismatch",
                    f"{path}.represented_q",
                    f"expected V2 representation {expected_q!r} of requested Q",
                )
            )
        for name in ("mean", "slope", "intercept", "seed"):
            expected = _binary32(getattr(segment.source, name), f"{path}.source.{name}")
            if not _same_numeric(getattr(segment.represented, name), expected):
                violations.append(
                    bc.ConstraintViolation(
                        "represented_parameter_mismatch",
                        f"{path}.represented.{name}",
                        f"expected V2 representation {expected!r} of source {name}",
                    )
                )
        if violations:
            return violations
        parameters = segment.represented
        for local_index, residual in enumerate(segment.residuals):
            sample_path = f"{path}.residuals[{local_index}]"
            prediction = (
                float(parameters.mean)
                if segment.requested.predictor == "mean"
                else float(parameters.intercept) + float(parameters.slope) * local_index
            )
            bc._real(prediction, f"{sample_path}.prediction")
            value = source.samples[segment.requested.span.start_idx + local_index]
            difference = value - prediction
            bc._real(difference, f"{sample_path}.difference")
            # V2 quantizes a float residual / represented Q with ties-to-even.
            ratio = float(difference) / segment.represented_q
            bc._real(ratio, f"{sample_path}.ratio")
            expected_residual = round(ratio)
            bc._integer(expected_residual, sample_path, bc.INT32_MIN, bc.INT32_MAX)
            if residual != expected_residual:
                violations.append(
                    bc.ConstraintViolation(
                        "residual_correspondence",
                        sample_path,
                        f"expected {expected_residual}, observed {residual}",
                    )
                )
            bc._real(
                prediction + residual * segment.represented_q,
                f"{sample_path}.reconstruction",
            )
    except bc.ContractError as exc:
        violations.extend(exc.violations)
    return violations


@_evaluation_boundary
def check_explicit_plan(
    source: ValidatedInput,
    policy: ResolvedPolicy,
    plan: bc.ExplicitPlan,
    *,
    segmentation: str = "explicit",
) -> bc.RejectedPlan | bc.EvaluationFailure | None:
    """Check requested permissions, all represented metadata and residuals.

    This verifies source-to-wire conversion and numerical correspondence, not
    a particular fitting implementation's provenance or final artifact fidelity.
    It does not call preparation, fitting or any S/P/Q/C strategy object.
    """
    rejection = _configuration(source, policy)
    if rejection is not None:
        return rejection
    try:
        bc._record(plan, bc.ExplicitPlan, "explicit")
    except bc.ContractError as exc:
        return bc.RejectedPlan(bc.RejectionStage.PLAN, exc.violations)
    rejection = check_requested_plan(
        source, policy, plan.requested, segmentation=segmentation
    )
    if rejection is not None:
        return rejection
    violations = []
    for index, segment in enumerate(plan.segments):
        violations.extend(_check_segment(source, segment, index))
    return _result(violations)


@_evaluation_boundary
def check_fidelity(
    source: ValidatedInput,
    policy: ResolvedPolicy,
    reconstructed: list[float] | tuple[float, ...],
) -> bc.RejectedPlan | bc.EvaluationFailure | None:
    """Check every original sample: max absolute error <= epsilon, exactly."""
    rejection = _configuration(source, policy)
    if rejection is not None:
        return rejection
    try:
        if type(reconstructed) not in (tuple, list):
            raise bc.ContractError(
                "sample_container", "reconstructed", "expected list or tuple"
            )
        values = tuple(reconstructed)
        if len(values) != len(source.samples):
            raise bc.ContractError(
                "reconstruction_count",
                "reconstructed",
                "count must match validated input",
            )
        maximum = 0
        worst_index = 0
        epsilon = Fraction(policy.effective.epsilon)
        for index, (original, observed) in enumerate(zip(source.samples, values)):
            bc._real(observed, f"reconstructed[{index}]")
            error = abs(Fraction(original) - Fraction(observed))
            # Retain the legacy overflow diagnostic for an outside-bound error.
            # This never decides eligibility: both comparisons are exact, even
            # for integer epsilon values near the finite binary64 ceiling.
            if error > sys.float_info.max and error > epsilon:
                bc._real(math.inf, f"fidelity.errors[{index}]")
            if error > maximum:
                maximum, worst_index = error, index
    except bc.ContractError as exc:
        return bc.RejectedPlan(bc.RejectionStage.PLAN, exc.violations)
    if maximum > epsilon:
        return _result(
            [
                bc.ConstraintViolation(
                    "constraint.max_abs_error",
                    f"reconstructed[{worst_index}]",
                    f"max_abs_error {maximum} exceeds epsilon "
                    f"{policy.effective.epsilon!r}",
                )
            ]
        )
    return None


def _error_upper_bound(error: Fraction) -> float:
    """Least binary64 value >= the exact nonnegative error, or +inf.

    Diagnostic only: exact comparisons above never use this rounded bound.
    Equality is retained when representable; nextafter rounds a measurement
    upward, never epsilon. Overflow has the sound upper bound +inf.
    """
    try:
        value = float(error)
    except OverflowError:
        return math.inf
    if Fraction(value) < error:
        value = math.nextafter(value, math.inf)
    return value


@_evaluation_boundary
def check_complete_size(
    policy: ResolvedPolicy,
    cost: bc.CostEvidence,
) -> bc.RejectedPlan | bc.EvaluationFailure | None:
    """Require observed complete artifact bytes, even without a size ceiling.

    Evidence is supplied by the future verifier. This constraint check cannot
    attest that bytes exist, reconcile a ledger or certify a round-trip.
    """
    try:
        bc._record(policy, ResolvedPolicy, "policy")
    except bc.ContractError as exc:
        return bc.RejectedPlan(bc.RejectionStage.CONFIGURATION, exc.violations)
    try:
        bc._record(cost, bc.CostEvidence, "cost")
    except bc.ContractError as exc:
        return bc.RejectedPlan(bc.RejectionStage.PLAN, exc.violations)
    if cost.kind is not bc.CostKind.OBSERVED_ARTIFACT or cost.scope != "artifact":
        return _result(
            [
                bc.ConstraintViolation(
                    "observed_artifact_required",
                    "cost",
                    "only observed complete artifact bytes are evidence",
                )
            ]
        )
    limit = policy.effective.max_artifact_bytes
    if limit is not None and cost.byte_count > limit:
        return _result(
            [
                bc.ConstraintViolation(
                    "constraint.max_artifact_bytes",
                    "cost.byte_count",
                    f"observed {cost.byte_count} complete bytes exceeds maximum {limit}",
                )
            ]
        )
    return None


@_evaluation_boundary
def check_final_constraints(
    source: ValidatedInput,
    policy: ResolvedPolicy,
    reconstructed: list[float] | tuple[float, ...],
    cost: bc.CostEvidence,
) -> bc.RejectedPlan | bc.EvaluationFailure | None:
    """Combine independent fidelity/size checks; never artifact acceptance."""
    rejection = _configuration(source, policy)
    if rejection is not None:
        return rejection
    violations = []
    for result in (
        check_fidelity(source, policy, reconstructed),
        check_complete_size(policy, cost),
    ):
        if type(result) is bc.EvaluationFailure:
            return result
        if result is not None:
            violations.extend(result.violations)
    return _result(violations)
