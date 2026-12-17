"""Private M002-B contracts; no adapters, numerical algorithms or Mediator.

S/P/Q/C remain separate, structurally substitutable strategies. Records accept
only immutable built-in containers and validated scalar values, without coercion.
RequestedPlan/ExplicitPlan are deeply immutable. Enum-bearing attestations and
declarations have frozen fields, but Python Enum members can carry attributes.
Runtime Protocol checks establish member presence, not operation signatures;
adapters must exercise operations and validate their outputs.
Inclusive spans and structural ceilings follow V2. Only constants are reused
from core; production code does not import this module.

An explicit plan is structurally resolved, NOT numerically verified. Represented
parameters are caller-supplied values, not a certificate of L32 conversion.
Conversion, quantization and source-dependent consistency checks belong to later
preparation/adapter and verification stages. No source/wire equality is assumed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Literal, Protocol, Sequence, runtime_checkable

from .core import (
    INT32_MAX,
    INT32_MIN,
    MAX_INPUT_BYTES,
    MAX_POINTS,
    MAX_RESIDUAL_BLOCK_BYTES,
    MAX_SEGMENT_POINTS,
    MAX_SEGMENTS,
)

PredictorId = Literal["mean", "linear"]
CodecId = Literal["raw", "varint", "zero-run"]


@dataclass(frozen=True, slots=True)
class ConstraintViolation:
    """Stable machine-readable location/code with an actionable diagnostic."""

    code: str
    path: str
    message: str

    def __post_init__(self) -> None:
        for field in ("code", "path", "message"):
            value = getattr(self, field)
            if type(value) is not str or not value:
                # The nested diagnostic has valid literals, so construction
                # terminates without recursive validation of the invalid value.
                raise ContractError(
                    "text_type",
                    f"violation.{field}",
                    "expected a nonempty built-in str",
                )


class ContractError(ValueError):
    """A deterministic structural rejection, not an internal evaluation error."""

    def __init__(self, code: str, path: str, message: str) -> None:
        self.violations = (ConstraintViolation(code, path, message),)
        super().__init__(f"{path}: {message} [{code}]")


def _integer(value: int, path: str, minimum: int, maximum: int) -> None:
    if type(value) is not int:
        raise ContractError(
            "integer_type", path, "expected a built-in int, excluding bool"
        )
    if not minimum <= value <= maximum:
        raise ContractError(
            "integer_range", path, f"expected {minimum} <= value <= {maximum}"
        )


def _real(value: float, path: str, *, positive: bool = False) -> None:
    if type(value) not in (int, float):
        raise ContractError(
            "numeric_type",
            path,
            "expected a built-in int or float, excluding bool",
        )
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        raise ContractError("nonfinite", path, "expected a finite numeric value")
    if positive and value <= 0:
        raise ContractError("positive_step", path, "expected Q > 0")


def _text(value: str, path: str) -> None:
    if type(value) is not str or not value:
        raise ContractError("text_type", path, "expected a nonempty built-in str")


def _choice(value: str, path: str, choices: tuple[str, ...]) -> None:
    if type(value) is not str or value not in choices:
        raise ContractError(
            "unsupported_identifier", path, f"expected one of {choices}"
        )


def _record(value: object, kind: type, path: str) -> None:
    # Exact types also exclude subclasses with additional mutable state.
    if type(value) is not kind:
        raise ContractError("record_type", path, f"expected {kind.__name__}")


def _tuple(value: tuple, path: str) -> None:
    if type(value) is not tuple:
        raise ContractError("tuple_type", path, "expected a built-in tuple")


def _bytes(value: bytes, path: str, maximum: int) -> None:
    if type(value) is not bytes:
        raise ContractError("bytes_type", path, "expected immutable built-in bytes")
    if len(value) > maximum:
        raise ContractError("byte_limit", path, f"expected at most {maximum} bytes")


@dataclass(frozen=True, slots=True)
class SegmentSpan:
    """V2 indices, both inclusive; a singleton has start_idx == end_idx."""

    start_idx: int
    end_idx: int

    def __post_init__(self) -> None:
        _integer(self.start_idx, "span.start_idx", 0, MAX_POINTS - 1)
        _integer(self.end_idx, "span.end_idx", 0, MAX_POINTS - 1)
        if self.end_idx < self.start_idx:
            raise ContractError(
                "segment_extent", "span", "end_idx must be >= start_idx"
            )
        _integer(self.sample_count, "span.sample_count", 1, MAX_SEGMENT_POINTS)

    @property
    def sample_count(self) -> int:
        return self.end_idx - self.start_idx + 1


@dataclass(frozen=True, slots=True)
class SourcePredictionParameters:
    """Fitting output, retaining even the inactive V2 fields without rounding."""

    mean: float
    slope: float
    intercept: float
    seed: float

    def __post_init__(self) -> None:
        for name in ("mean", "slope", "intercept", "seed"):
            _real(getattr(self, name), f"source.{name}")


@dataclass(frozen=True, slots=True)
class RepresentedPredictorParameters:
    """Declared wire-side values; L32 conversion is not performed or certified."""

    mean: float
    slope: float
    intercept: float
    seed: float

    def __post_init__(self) -> None:
        for name in ("mean", "slope", "intercept", "seed"):
            _real(getattr(self, name), f"represented.{name}")


@dataclass(frozen=True, slots=True)
class RequestedSegment:
    span: SegmentSpan
    predictor: PredictorId
    requested_q: float

    def __post_init__(self) -> None:
        _record(self.span, SegmentSpan, "segment.span")
        _choice(self.predictor, "segment.predictor", ("mean", "linear"))
        _real(self.requested_q, "segment.requested_q", positive=True)


def _partition(sample_count: int, segments: tuple[RequestedSegment, ...]) -> None:
    _integer(sample_count, "plan.sample_count", 1, MAX_POINTS)
    _tuple(segments, "plan.segments")
    _integer(len(segments), "plan.segments.count", 1, MAX_SEGMENTS)
    expected_start = 0
    for index, segment in enumerate(segments):
        path = f"plan.segments[{index}]"
        _record(segment, RequestedSegment, path)
        if segment.span.end_idx >= sample_count:
            raise ContractError(
                "segment_bounds", path, "endpoint exceeds declared sample count"
            )
        if segment.span.start_idx != expected_start:
            raise ContractError(
                "partition_contiguity", path, f"expected start_idx {expected_start}"
            )
        expected_start = segment.span.end_idx + 1
    if expected_start != sample_count:
        raise ContractError(
            "partition_coverage",
            "plan.segments",
            f"expected coverage of {sample_count} samples",
        )


@dataclass(frozen=True, slots=True)
class RequestedPlan:
    """Explicit choices, without fitting, implicit defaults or codec selection.

    The single codec applies to every residual block in this V2 stream. Codec
    state/runs reset at segment boundaries as required by the existing decoder.
    There is deliberately no codec field on either segment record or payload.
    """

    sample_count: int
    segments: tuple[RequestedSegment, ...]
    codec: CodecId

    def __post_init__(self) -> None:
        _partition(self.sample_count, self.segments)
        _choice(self.codec, "plan.codec", ("raw", "varint", "zero-run"))


@dataclass(frozen=True, slots=True)
class ResolvedSegment:
    """Separate source/requested and represented values plus int32 residuals.

    The count/domain is checked here. Whether these residuals match the source,
    represented predictor and represented Q requires later preparation/verification.
    """

    requested: RequestedSegment
    source: SourcePredictionParameters
    represented: RepresentedPredictorParameters
    represented_q: float
    residuals: tuple[int, ...]

    def __post_init__(self) -> None:
        _record(self.requested, RequestedSegment, "resolved.requested")
        _record(self.source, SourcePredictionParameters, "resolved.source")
        _record(
            self.represented, RepresentedPredictorParameters, "resolved.represented"
        )
        _real(self.represented_q, "resolved.represented_q", positive=True)
        _tuple(self.residuals, "resolved.residuals")
        if len(self.residuals) != self.requested.span.sample_count:
            raise ContractError(
                "residual_count",
                "resolved.residuals",
                "expected one residual per segment sample",
            )
        for index, residual in enumerate(self.residuals):
            _integer(residual, f"resolved.residuals[{index}]", INT32_MIN, INT32_MAX)


@dataclass(frozen=True, slots=True)
class ExplicitPlan:
    """Structurally resolved plan; no claim of representability or fidelity."""

    requested: RequestedPlan
    segments: tuple[ResolvedSegment, ...]

    def __post_init__(self) -> None:
        _record(self.requested, RequestedPlan, "explicit.requested")
        _tuple(self.segments, "explicit.segments")
        if len(self.segments) != len(self.requested.segments):
            raise ContractError(
                "segment_count",
                "explicit.segments",
                "expected one resolved segment per requested segment",
            )
        for index, (resolved, requested) in enumerate(
            zip(self.segments, self.requested.segments)
        ):
            path = f"explicit.segments[{index}]"
            _record(resolved, ResolvedSegment, path)
            if resolved.requested != requested:
                raise ContractError(
                    "request_mismatch",
                    path,
                    "resolved segment must retain the requested span, predictor and Q",
                )

    @property
    def sample_count(self) -> int:
        return self.requested.sample_count

    @property
    def codec(self) -> CodecId:
        return self.requested.codec


@dataclass(frozen=True, slots=True)
class EncodedResidualPayload:
    """One block's bytes, excluding framing; codec is a stream-level choice.

    Count and size are structural checks. Decodability and exact consumption of
    the payload must be checked by the coding adapter and later verifier.
    """

    residual_count: int
    data: bytes

    def __post_init__(self) -> None:
        _integer(self.residual_count, "payload.residual_count", 1, MAX_SEGMENT_POINTS)
        _bytes(self.data, "payload.data", MAX_RESIDUAL_BLOCK_BYTES)
        if not self.data:
            raise ContractError(
                "empty_payload", "payload.data", "expected encoded residual bytes"
            )


class StateScope(Enum):
    NONE = "none"
    SAMPLE = "sample"
    SEGMENT = "segment"
    BLOCK = "block"
    STREAM = "stream"


@dataclass(frozen=True, slots=True)
class StrategyDeclaration:
    """Capabilities/dependency names are explicit, not registry/discovery keys.

    Dependencies name all required input, represented parameters or carried state;
    hidden globals and decoder dependencies on original samples are forbidden.
    reset() is called at reset_scope boundaries and restores initial state. For
    stateless strategies both scopes are NONE and reset() is a no-op.
    """

    strategy_id: str
    capabilities: tuple[str, ...]
    state_dependencies: tuple[str, ...]
    state_scope: StateScope
    reset_scope: StateScope

    def __post_init__(self) -> None:
        _text(self.strategy_id, "strategy.strategy_id")
        for name in ("capabilities", "state_dependencies"):
            values = getattr(self, name)
            _tuple(values, f"strategy.{name}")
            for index, value in enumerate(values):
                _text(value, f"strategy.{name}[{index}]")
        if not self.capabilities:
            raise ContractError(
                "missing_capabilities",
                "strategy.capabilities",
                "declare at least one capability",
            )
        _record(self.state_scope, StateScope, "strategy.state_scope")
        _record(self.reset_scope, StateScope, "strategy.reset_scope")
        if (self.state_scope is StateScope.NONE) != (
            self.reset_scope is StateScope.NONE
        ):
            raise ContractError(
                "reset_scope",
                "strategy.reset_scope",
                "stateful strategies require an explicit reset boundary",
            )
        if self.state_scope is not StateScope.NONE and not self.state_dependencies:
            raise ContractError(
                "missing_state_dependencies",
                "strategy.state_dependencies",
                "stateful strategies must name their state dependencies",
            )


@runtime_checkable
class SegmentationStrategy(Protocol):
    @property
    def declaration(self) -> StrategyDeclaration: ...

    def reset(self) -> None: ...

    def propose(self, samples: Sequence[float]) -> tuple[SegmentSpan, ...]:
        """Propose ordered inclusive spans; the plan boundary checks coverage."""
        ...


@runtime_checkable
class PredictionStrategy(Protocol):
    @property
    def declaration(self) -> StrategyDeclaration: ...

    @property
    def predictor(self) -> PredictorId: ...

    def reset(self) -> None: ...

    def fit(self, samples: Sequence[float]) -> SourcePredictionParameters: ...

    def predict(
        self, parameters: RepresentedPredictorParameters, sample_count: int
    ) -> tuple[float, ...]:
        """Predict at segment-local indices 0..N-1, without original samples."""
        ...


@runtime_checkable
class QuantizationStrategy(Protocol):
    """Declare rounding/reconstruction rules as capabilities; never choose Q."""

    @property
    def declaration(self) -> StrategyDeclaration: ...

    def reset(self) -> None: ...

    def quantize(self, residuals: Sequence[float], *, step: float) -> tuple[int, ...]:
        """Use the explicit represented step, yielding signed int32 values."""
        ...

    def reconstruct(
        self, residuals: Sequence[int], *, step: float
    ) -> tuple[float, ...]: ...


@runtime_checkable
class CodingStrategy(Protocol):
    """Reversible int32 coding; no predictor or quantizer dependency.

    A V2 adapter uses one codec for the stream and resets block state at every
    segment. decode must recover exactly residual_count integers and consume all
    bytes. No external model/cache may be required by the decoder.
    """

    @property
    def declaration(self) -> StrategyDeclaration: ...

    @property
    def codec(self) -> CodecId: ...

    def reset(self) -> None: ...

    def encode(self, residuals: Sequence[int]) -> EncodedResidualPayload: ...

    def decode(self, payload: EncodedResidualPayload) -> tuple[int, ...]: ...


class CostKind(Enum):
    ESTIMATED = "estimated"
    EXACT_COMPONENT = "exact_component_before_serialization"
    OBSERVED_ARTIFACT = "observed_artifact"


@dataclass(frozen=True, slots=True)
class CostEvidence:
    kind: CostKind
    byte_count: int
    scope: str

    def __post_init__(self) -> None:
        _record(self.kind, CostKind, "cost.kind")
        _integer(self.byte_count, "cost.byte_count", 0, MAX_INPUT_BYTES)
        _text(self.scope, "cost.scope")
        if self.kind is CostKind.OBSERVED_ARTIFACT and self.scope != "artifact":
            raise ContractError(
                "cost_scope",
                "cost.scope",
                "observed cost must cover the complete artifact",
            )


class VerificationCheck(Enum):
    ROUND_TRIP = "serialized_and_decoded"
    FIDELITY = "final_reconstruction_fidelity"
    METADATA = "metadata_preserved"
    DECODER_AUTONOMY = "decoder_autonomous"
    COMPLETE_COST = "complete_cost_reconciled"


@dataclass(frozen=True, slots=True)
class VerificationEvidence:
    """Attestation supplied by the future verifier, not produced by plan validation.

    checks lists only checks that actually passed for this artifact and source.
    These records cannot prove that a caller's attestation is truthful; constructing
    one is the verifier's responsibility. Partial evidence cannot yield success.
    """

    verifier_id: str
    decoded_sample_count: int
    checks: tuple[VerificationCheck, ...]

    def __post_init__(self) -> None:
        _text(self.verifier_id, "verification.verifier_id")
        _integer(
            self.decoded_sample_count,
            "verification.decoded_sample_count",
            1,
            MAX_POINTS,
        )
        _tuple(self.checks, "verification.checks")
        for check in self.checks:
            _record(check, VerificationCheck, "verification.checks")
        if len(set(self.checks)) != len(self.checks):
            raise ContractError(
                "duplicate_check", "verification.checks", "checks must be unique"
            )


@dataclass(frozen=True, slots=True)
class VerifiedArtifact:
    """Success requires a verifier's complete attestation and observed byte cost.

    No estimated/component cost or merely structurally valid plan is acceptance.
    This is a result contract, not an implementation of the verification stage.
    """

    plan: ExplicitPlan
    artifact: bytes
    cost: CostEvidence
    verification: VerificationEvidence

    def __post_init__(self) -> None:
        _record(self.plan, ExplicitPlan, "result.plan")
        _bytes(self.artifact, "result.artifact", MAX_INPUT_BYTES)
        _record(self.cost, CostEvidence, "result.cost")
        _record(self.verification, VerificationEvidence, "result.verification")
        if not self.artifact:
            raise ContractError(
                "empty_artifact", "result.artifact", "expected a serialized artifact"
            )
        if (
            self.cost.kind is not CostKind.OBSERVED_ARTIFACT
            or self.cost.byte_count != len(self.artifact)
        ):
            raise ContractError(
                "observed_cost_required",
                "result.cost",
                "expected observed complete artifact length",
            )
        if set(self.verification.checks) != set(VerificationCheck):
            raise ContractError(
                "verification_required",
                "result.verification",
                "all final verification checks must have passed",
            )
        if self.verification.decoded_sample_count != self.plan.sample_count:
            raise ContractError(
                "decoded_count",
                "result.verification",
                "decoded count must match the plan",
            )


class RejectionStage(Enum):
    CONFIGURATION = "configuration"
    PLAN = "plan"


@dataclass(frozen=True, slots=True)
class RejectedPlan:
    stage: RejectionStage
    violations: tuple[ConstraintViolation, ...]

    def __post_init__(self) -> None:
        _record(self.stage, RejectionStage, "rejection.stage")
        _tuple(self.violations, "rejection.violations")
        if not self.violations:
            raise ContractError(
                "missing_violations",
                "rejection.violations",
                "expected at least one rejection reason",
            )
        for violation in self.violations:
            _record(violation, ConstraintViolation, "rejection.violations")


@dataclass(frozen=True, slots=True)
class EvaluationFailure:
    """Internal failure, distinct from an inadmissible configuration or plan."""

    stage: str
    code: str
    message: str

    def __post_init__(self) -> None:
        for name in ("stage", "code", "message"):
            _text(getattr(self, name), f"failure.{name}")


EvaluationResult = VerifiedArtifact | RejectedPlan | EvaluationFailure
