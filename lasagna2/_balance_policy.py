"""Private M002-D configuration resolution, without strategy execution.

Allowlist order is retained, including binary32 collisions between distinct Q
requests. Defaults are explicit record fields, never fallback strategies. Fixed
and adaptive controls describe proposals; hard limits are checked independently
against each actual plan. Adaptive MSE is not a fidelity certificate.

Only valid requests enter ResolvedPolicy. Malformed request records may be
constructed so resolve_policy can return the existing structured rejection.
Unexpected implementation exceptions become EvaluationFailure at the resolution
boundary; they are never configuration rejection or ordinary infeasibility.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field, replace

from . import _balance_contracts as bc


@dataclass(frozen=True, slots=True)
class PolicyRequest:
    epsilon: float
    quantization_steps: tuple[float, ...]
    segmentation_strategies: tuple[str, ...] = ("v2-fixed", "v2-adaptive", "explicit")
    predictors: tuple[bc.PredictorId, ...] = ("mean", "linear")
    codecs: tuple[bc.CodecId, ...] = ("raw", "varint", "zero-run")
    fixed_segment_length: int = 64
    adaptive_min_length: int = 32
    adaptive_max_length: int = 128
    adaptive_guide_predictor: bc.PredictorId = "linear"
    adaptive_mse_threshold: float = 0.5
    explicit_partition: tuple[bc.SegmentSpan, ...] | None = None
    min_segment_length: int = 1
    max_segment_length: int = bc.MAX_SEGMENT_POINTS
    max_segments: int = bc.MAX_SEGMENTS
    mandatory_boundaries: tuple[int, ...] = ()
    prohibited_boundaries: tuple[int, ...] = ()
    allow_short_final_segment: bool = False
    max_artifact_bytes: int | None = None
    quantization_strategy: str = "v2-explicit-step"
    rounding: str = "ties-to-even"
    predictor_selection: str = "explicit"
    codec_selection: str = "explicit"
    codec_scope: str = "stream"
    max_time_seconds: float | None = None
    max_memory_bytes: int | None = None
    threads: int | None = None
    search_budget: int | None = None


def _reject(code: str, path: str, message: str) -> None:
    raise bc.ContractError(code, path, message)


def _allowlist(values: tuple, path: str, choices: tuple[str, ...]) -> None:
    bc._tuple(values, path)
    if not values:
        _reject("empty_allowlist", path, "permit at least one strategy")
    for index, value in enumerate(values):
        bc._choice(value, f"{path}[{index}]", choices)
    if len(set(values)) != len(values):
        _reject("duplicate_identifier", path, "strategy identities must be unique")


def _nonnegative(value: float, path: str) -> None:
    bc._real(value, path)
    if value < 0:
        _reject("nonnegative", path, "expected a value >= 0")


def _represented_step(value: float, path: str) -> float:
    """Same <f packing and positivity rules as core._round_segment_entry_v2.

    Packing just Q avoids constructing a synthetic segment or fitting P. Only
    documented numeric packing failures are translated to configuration errors.
    """
    bc._real(value, path, positive=True)
    try:
        represented = struct.unpack("<f", struct.pack("<f", value))[0]
    except (OverflowError, struct.error) as exc:
        raise bc.ContractError(
            "q_unrepresentable", path, "Q must be representable as finite V2 binary32"
        ) from exc
    if not math.isfinite(represented) or represented <= 0:
        _reject("q_unrepresentable", path, "represented V2 Q must be finite and > 0")
    return represented


def _effective(request: PolicyRequest) -> PolicyRequest:
    bc._record(request, PolicyRequest, "policy")
    _allowlist(
        request.segmentation_strategies,
        "policy.segmentation_strategies",
        ("v2-fixed", "v2-adaptive", "explicit"),
    )
    _allowlist(request.predictors, "policy.predictors", ("mean", "linear"))
    _allowlist(request.codecs, "policy.codecs", ("raw", "varint", "zero-run"))
    for name, choices in (
        ("quantization_strategy", ("v2-explicit-step",)),
        ("rounding", ("ties-to-even",)),
        ("predictor_selection", ("explicit",)),
        ("codec_selection", ("explicit",)),
        ("codec_scope", ("stream",)),
    ):
        bc._choice(getattr(request, name), f"policy.{name}", choices)
    bc._tuple(request.quantization_steps, "policy.quantization_steps")
    if not request.quantization_steps:
        _reject("empty_allowlist", "policy.quantization_steps", "permit at least one Q")
    steps = tuple(
        _represented_step(value, f"policy.quantization_steps[{index}]")
        for index, value in enumerate(request.quantization_steps)
    )
    for name in (
        "fixed_segment_length",
        "adaptive_min_length",
        "adaptive_max_length",
        "min_segment_length",
        "max_segment_length",
    ):
        bc._integer(getattr(request, name), f"policy.{name}", 1, bc.MAX_SEGMENT_POINTS)
    for minimum, maximum in (
        ("adaptive_min_length", "adaptive_max_length"),
        ("min_segment_length", "max_segment_length"),
    ):
        if getattr(request, minimum) > getattr(request, maximum):
            _reject("segment_limits", f"policy.{maximum}", f"must be >= {minimum}")
    bc._integer(request.max_segments, "policy.max_segments", 1, bc.MAX_SEGMENTS)
    bc._choice(
        request.adaptive_guide_predictor,
        "policy.adaptive_guide_predictor",
        ("mean", "linear"),
    )
    _nonnegative(request.adaptive_mse_threshold, "policy.adaptive_mse_threshold")
    for name in ("mandatory_boundaries", "prohibited_boundaries"):
        values = getattr(request, name)
        bc._tuple(values, f"policy.{name}")
        for index, value in enumerate(values):
            bc._integer(value, f"policy.{name}[{index}]", 1, bc.MAX_POINTS - 1)
        if len(set(values)) != len(values):
            _reject("duplicate_boundary", f"policy.{name}", "boundaries must be unique")
    if set(request.mandatory_boundaries).intersection(request.prohibited_boundaries):
        _reject(
            "boundary_conflict",
            "policy.boundaries",
            "a boundary cannot be both mandatory and prohibited",
        )
    if type(request.allow_short_final_segment) is not bool:
        _reject(
            "boolean_type", "policy.allow_short_final_segment", "expected built-in bool"
        )
    if request.explicit_partition is not None:
        bc._tuple(request.explicit_partition, "policy.explicit_partition")
        bc._integer(
            len(request.explicit_partition),
            "policy.explicit_partition.count",
            1,
            bc.MAX_SEGMENTS,
        )
        expected = 0
        for index, span in enumerate(request.explicit_partition):
            path = f"policy.explicit_partition[{index}]"
            bc._record(span, bc.SegmentSpan, path)
            if span.start_idx != expected:
                _reject("partition_contiguity", path, f"expected start_idx {expected}")
            expected = span.end_idx + 1
        if "explicit" not in request.segmentation_strategies:
            _reject(
                "partition_strategy",
                "policy.explicit_partition",
                "caller partition requires permission for explicit segmentation",
            )
    _nonnegative(request.epsilon, "policy.epsilon")
    if request.max_artifact_bytes is not None:
        bc._integer(
            request.max_artifact_bytes,
            "policy.max_artifact_bytes",
            1,
            bc.MAX_INPUT_BYTES,
        )
    for name in ("max_time_seconds", "max_memory_bytes", "threads", "search_budget"):
        if getattr(request, name) is not None:
            _reject(
                "unsupported_resource_enforcement",
                f"policy.{name}",
                "M002-D does not implement enforcement of this resource request",
            )
    return replace(request, quantization_steps=steps)


@dataclass(frozen=True, slots=True)
class ResolvedPolicy:
    """Validated immutable request and effective values; only Q is rounded.

    Effective controls/limits equal the requested ones. A caller partition, when
    present, binds every plan regardless of its declared proposal strategy.
    No resource enforcement is claimed by this record.
    """

    requested: PolicyRequest
    effective: PolicyRequest = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "effective", _effective(self.requested))


def resolve_policy(
    request: PolicyRequest,
) -> ResolvedPolicy | bc.RejectedPlan | bc.EvaluationFailure:
    """Return a deterministic configuration or its first structural violation.

    A valid configuration says nothing about feasibility of any explicit plan.
    No input, segmentation, predictor, quantizer or codec is executed here.
    """
    try:
        return ResolvedPolicy(request)
    except bc.ContractError as exc:
        return bc.RejectedPlan(bc.RejectionStage.CONFIGURATION, exc.violations)
    except Exception as exc:  # noqa: BLE001 - explicit internal-failure result boundary
        return bc.EvaluationFailure(
            "policy",
            "internal_evaluation_failure",
            f"unexpected {type(exc).__name__} during configuration resolution: {exc}",
        )
