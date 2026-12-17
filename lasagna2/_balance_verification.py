"""Private M002-F independent wire verification and one explicit evaluation.

No search, proposal, fallback or threshold relaxation. The verifier takes only
bytes, canonical samples, expected context and resolved constraints. It never
uses an encoder plan, reconstruction buffer or prepared residual objects.

Wire restrictions certify represented choices and partition shape. They cannot
certify the proposal algorithm, fitting provenance, original unrounded Q,
rounding history, reset implementation, preferences or resource expenditure.
The supported public decoder is called with artifact bytes alone.
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from fractions import Fraction

from . import _balance_accounting as ba
from . import _balance_contracts as bc
from . import _balance_ingredients as bi
from . import _balance_specification as bs
from . import _balance_v2 as bv
from . import core
from ._balance_policy import ResolvedPolicy

# Retain the already qualified result contract; do not invent a parallel success.
AcceptedArtifact = bc.VerifiedArtifact

ENCODER_ONLY = (
    "segmentation algorithm and adaptive MSE provenance",
    "source fitting parameters and fitting algorithm",
    "requested Q before binary32 conversion",
    "quantization rounding history and encoder reset implementation",
    "strategy preferences and resource expenditure",
)


@dataclass(frozen=True, slots=True)
class ExpectedContext:
    dt: float = 1.0
    t0: str = "1970-01-01T00:00:00Z"
    unit: str = "unknown"

    def __post_init__(self) -> None:
        bs.ValidatedInput((0.0,), self.dt, self.t0, self.unit)


@dataclass(frozen=True, slots=True)
class WireSegment:
    span: bc.SegmentSpan
    predictor: bc.PredictorId
    parameters: bc.RepresentedPredictorParameters
    q: float


@dataclass(frozen=True, slots=True)
class WireInspection:
    context: ExpectedContext
    segments: tuple[WireSegment, ...]
    codec: bc.CodecId
    ledger: ba.ArtifactLedger
    residuals: tuple[tuple[int, ...], ...]


@dataclass(frozen=True, slots=True)
class ArtifactVerification:
    """Independent evidence, intentionally without an encoder plan.

    DECODER_AUTONOMY attests the bytes-only invocation of the supported decoder.
    Separate-process qualification is tested, not spawned on every evaluation.
    Extra bounded JSON members are permitted; expected context covers dt/t0/unit.
    max_abs_error is an upward-rounded binary64 upper bound (+inf on overflow),
    not the acceptance predicate, which compares exact rational values.
    """

    wire: WireInspection
    reconstructed: tuple[float, ...]
    max_abs_error: float
    evidence: bc.VerificationEvidence
    encoder_only: tuple[str, ...] = ENCODER_ONLY


def _failure(stage: str, exc: Exception) -> bc.EvaluationFailure:
    return bc.EvaluationFailure(
        stage,
        "internal_evaluation_failure",
        f"unexpected {type(exc).__name__} during explicit evaluation: {exc}",
    )


def _require(condition: bool, code: str, path: str, message: str) -> None:
    if not condition:
        raise bc.ContractError(code, path, message)


def _partition_shape(segments: tuple[WireSegment, ...], policy: ResolvedPolicy) -> bool:
    """Existence of a permitted shape, never proof of a proposal algorithm."""
    p = policy.effective
    for strategy in p.segmentation_strategies:
        if strategy == "explicit":
            return True
        lengths = tuple(s.span.sample_count for s in segments)
        if strategy == "v2-fixed":
            if all(n == p.fixed_segment_length for n in lengths[:-1]) and (
                lengths[-1] == p.fixed_segment_length
                or (
                    p.allow_short_final_segment and lengths[-1] < p.fixed_segment_length
                )
            ):
                return True
        elif all(
            n <= p.adaptive_max_length
            and (
                n >= p.adaptive_min_length
                or (i == len(lengths) - 1 and p.allow_short_final_segment)
            )
            for i, n in enumerate(lengths)
        ):
            return True
    return False


def _inspect_wire(
    artifact: bytes, source: bs.ValidatedInput, policy: ResolvedPolicy
) -> WireInspection:
    ledger = ba.inspect_v2(artifact)
    # Revalidate the observed ledger even if an inspector implementation is replaced.
    ledger.__post_init__()
    _require(
        ledger.total_bytes == len(artifact),
        "ledger_consumption",
        "ledger",
        "observed ledger must consume the complete artifact",
    )
    header = core.FILE_HEADER_STRUCT.unpack_from(artifact)
    _require(
        header[4] == len(source.samples),
        "sample_count",
        "wire.sample_count",
        "wire count must match canonical originals",
    )
    context_interval = ledger.intervals[1]
    context = json.loads(artifact[context_interval.start : context_interval.end])
    observed_context = ExpectedContext(
        context["sampling"]["dt"], context["sampling"]["t0"], context["unit"]
    )
    _require(
        observed_context == ExpectedContext(source.dt, source.t0, source.unit),
        "context_mismatch",
        "wire.context",
        "expected context metadata must be preserved",
    )
    segments = []
    for interval in ledger.intervals:
        if interval.kind != "segment":
            continue
        start, end, predictor, mean, slope, intercept, q, seed = (
            core.SEGMENT_ENTRY_V2_STRUCT.unpack_from(artifact, interval.start)
        )
        _require(
            predictor in (0, 1),
            "predictor_permission",
            "wire.predictor",
            "M002 supports only mean and linear, excluding random walk",
        )
        segments.append(
            WireSegment(
                bc.SegmentSpan(start, end),
                "mean" if predictor == 0 else "linear",
                bc.RepresentedPredictorParameters(mean, slope, intercept, seed),
                q,
            )
        )
    segments = tuple(segments)
    section = next(i for i in ledger.intervals if i.kind == "residual_section_header")
    codec_id = core.RESIDUAL_SECTION_HEADER_STRUCT.unpack_from(artifact, section.start)[
        0
    ]
    codec = {
        core.RESIDUAL_CODEC_RAW_INT32: "raw",
        core.RESIDUAL_CODEC_VARINT: "varint",
        core.RESIDUAL_CODEC_ZERO_RUN_VARINT: "zero-run",
    }[codec_id]
    p = policy.effective
    _require(
        codec in p.codecs, "codec_permission", "wire.codec", "codec is not permitted"
    )
    _require(
        len(segments) <= p.max_segments,
        "constraint.max_segments",
        "wire.segments",
        "segment count exceeds the resolved limit",
    )
    for index, segment in enumerate(segments):
        path = f"wire.segments[{index}]"
        _require(
            segment.predictor in p.predictors,
            "predictor_permission",
            path,
            "represented predictor is not permitted",
        )
        _require(
            segment.q in p.quantization_steps,
            "represented_q_permission",
            path,
            "represented Q is not in the resolved binary32 allowlist",
        )
        length = segment.span.sample_count
        _require(
            length <= p.max_segment_length,
            "constraint.max_segment_length",
            path,
            "segment exceeds the maximum length",
        )
        _require(
            length >= p.min_segment_length
            or (index == len(segments) - 1 and p.allow_short_final_segment),
            "constraint.min_segment_length",
            path,
            "segment is shorter than permitted",
        )
    spans = tuple(s.span for s in segments)
    _require(
        p.explicit_partition is None or spans == p.explicit_partition,
        "constraint.explicit_partition",
        "wire.segments",
        "caller partition differs",
    )
    boundaries = {s.start_idx for s in spans[1:]}
    for boundary in p.mandatory_boundaries:
        _require(
            boundary in boundaries,
            "constraint.mandatory_boundary",
            "wire.boundaries",
            f"missing required boundary {boundary}",
        )
    for boundary in p.prohibited_boundaries:
        _require(
            boundary not in boundaries,
            "constraint.prohibited_boundary",
            "wire.boundaries",
            f"prohibited boundary {boundary} is present",
        )
    _require(
        _partition_shape(segments, policy),
        "segmentation_shape",
        "wire.segments",
        "partition does not match any permitted strategy shape",
    )
    # Decode/re-encode each wire slice for canonical content and full consumption.
    # These are fresh wire payload records, never encoder preparation objects.
    coder = {
        "raw": bi.RawCoding,
        "varint": bi.VarintCoding,
        "zero-run": bi.ZeroRunCoding,
    }[codec]()
    residuals = []
    for interval in ledger.intervals:
        if interval.kind == "residual_payload":
            count = segments[interval.segment_id].span.sample_count
            try:
                residuals.append(
                    coder.decode(
                        bc.EncodedResidualPayload(
                            count, artifact[interval.start : interval.end]
                        )
                    )
                )
            except ValueError as exc:
                # Contract diagnostics and these frozen core parser failures
                # describe malformed bytes. Unknown coder failures are internal.
                if not isinstance(exc, bc.ContractError) and str(exc) not in (
                    "Truncated varint",
                    "Varint too long",
                    "Invalid zero-run length",
                    "Zero-run exceeds declared residual count",
                    "Decoded residual count exceeds declaration",
                    "Decoded residual count does not match declaration",
                ):
                    raise
                raise bc.ContractError(
                    "invalid_payload",
                    f"wire.payloads[{interval.segment_id}]",
                    "expected complete canonical signed-int32 residual coding",
                ) from exc
    # Reconcile the complete observed layout even without pre-encoding costs.
    observed_components = ba.ComponentCost(
        context_interval.byte_count,
        tuple(i.byte_count for i in ledger.intervals if i.kind == "residual_payload"),
    )
    ba.CostReconciliation(observed_components, ledger, len(artifact))
    return WireInspection(observed_context, segments, codec, ledger, tuple(residuals))


def _check_emission(plan: bc.ExplicitPlan, wire: WireInspection) -> None:
    """Encoder-side consistency, deliberately outside independent verification."""
    _require(
        plan.codec == wire.codec and len(plan.segments) == len(wire.segments),
        "emission_mismatch",
        "emission",
        "serialized decisions differ from explicit plan",
    )
    for segment, observed, residuals in zip(
        plan.segments, wire.segments, wire.residuals
    ):
        expected = segment.represented
        actual = observed.parameters
        _require(
            segment.requested.span == observed.span
            and segment.requested.predictor == observed.predictor
            and struct.pack(
                "<fffff",
                expected.mean,
                expected.slope,
                expected.intercept,
                segment.represented_q,
                expected.seed,
            )
            == struct.pack(
                "<fffff",
                actual.mean,
                actual.slope,
                actual.intercept,
                observed.q,
                actual.seed,
            )
            and segment.residuals == residuals,
            "emission_mismatch",
            "emission",
            "serialized metadata/residuals differ from explicit plan",
        )


def _decode_and_check(
    artifact: bytes,
    source: bs.ValidatedInput,
    policy: ResolvedPolicy,
    wire: WireInspection,
) -> ArtifactVerification | bc.RejectedPlan | bc.EvaluationFailure:
    decoded = core.decode_timeseries(artifact)
    _require(
        (decoded.dt, decoded.t0, decoded.unit) == (source.dt, source.t0, source.unit),
        "decoder_metadata",
        "decoded.context",
        "decoder must preserve wire context",
    )
    result = bs.check_final_constraints(
        source, policy, decoded.values, wire.ledger.evidence
    )
    if result is not None:
        return result
    values = tuple(decoded.values)
    maximum = bs._error_upper_bound(
        max(
            abs(Fraction(original) - Fraction(value))
            for original, value in zip(source.samples, values)
        )
    )
    return ArtifactVerification(
        wire,
        values,
        maximum,
        bc.VerificationEvidence(
            "m002f-independent-v2", len(values), tuple(bc.VerificationCheck)
        ),
    )


def verify_artifact(
    artifact: bytes,
    samples: list[float] | tuple[float, ...],
    expected_context: ExpectedContext,
    policy: ResolvedPolicy,
) -> ArtifactVerification | bc.RejectedPlan | bc.EvaluationFailure:
    """Independently verify one untrusted artifact; no plan/state arguments exist."""
    stage = "preliminary"
    try:
        try:
            bc._record(expected_context, ExpectedContext, "expected_context")
        except bc.ContractError as exc:
            return bc.RejectedPlan(bc.RejectionStage.CONFIGURATION, exc.violations)
        source = bs.check_preliminary(
            samples,
            policy,
            dt=expected_context.dt,
            t0=expected_context.t0,
            unit=expected_context.unit,
        )
        if type(source) is not bs.ValidatedInput:
            return source
        stage = "wire_inspection"
        try:
            wire = _inspect_wire(artifact, source, policy)
        except bc.ContractError as exc:
            return bc.RejectedPlan(bc.RejectionStage.PLAN, exc.violations)
        stage = "public_decode"
        return _decode_and_check(artifact, source, policy, wire)
    except Exception as exc:  # noqa: BLE001 - explicit failure boundary
        return _failure(stage, exc)


def evaluate_explicit_plan(
    samples: list[float] | tuple[float, ...],
    policy: ResolvedPolicy,
    requested: bc.RequestedPlan,
    *,
    dt: float = 1.0,
    t0: str = "1970-01-01T00:00:00Z",
    unit: str = "unknown",
    segmentation: str = "explicit",
) -> bc.EvaluationResult:
    """Evaluate exactly one supplied plan; accepted bytes pass every final gate."""
    stage = "preliminary"
    try:
        source = bs.check_preliminary(samples, policy, dt=dt, t0=t0, unit=unit)
        if type(source) is not bs.ValidatedInput:
            return source
        stage = "requested_plan"
        result = bs.check_requested_plan(
            source, policy, requested, segmentation=segmentation
        )
        if result is not None:
            return result
        stage = "preparation"
        try:
            plan = bi.prepare_explicit_plan(source.samples, requested)
        except bi.NumericInfeasibility as exc:
            return bc.RejectedPlan(bc.RejectionStage.PLAN, exc.violations)
        stage = "request_integrity"
        bc._record(plan, bc.ExplicitPlan, "prepared")
        _require(
            plan.requested == requested,
            "request_mismatch",
            "prepared.requested",
            "preparation must retain caller sample count, partition, predictors, "
            "requested Q and codec",
        )
        stage = "represented_plan"
        result = bs.check_explicit_plan(source, policy, plan, segmentation=segmentation)
        if result is not None:
            if type(result) is bc.EvaluationFailure:
                return result
            return _failure(stage, RuntimeError(repr(result.violations)))
        stage = "payloads"
        blocks = tuple(
            bv.ResidualBlock(index, plan.codec, payload)
            for index, payload in enumerate(bi.prepare_residual_payloads(plan))
        )
        context = core.build_context_json(
            core.TimeSeries(list(source.samples), dt, t0, unit)
        )
        stage = "component_cost"
        components = ba.measure_components(plan, blocks, context)
        stage = "serialization"
        artifact = bv.assemble_v2(plan, blocks, context)
        stage = "wire_inspection"
        wire = _inspect_wire(artifact, source, policy)
        stage = "cost_reconciliation"
        ba.CostReconciliation(components, wire.ledger, len(artifact))
        stage = "emission_consistency"
        _check_emission(plan, wire)
        stage = "public_decode"
        verified = _decode_and_check(artifact, source, policy, wire)
        if type(verified) is not ArtifactVerification:
            return verified
        stage = "acceptance"
        return AcceptedArtifact(plan, artifact, wire.ledger.evidence, verified.evidence)
    except (
        Exception
    ) as exc:  # noqa: BLE001 - never classify unexpected failures as infeasible
        return _failure(stage, exc)
