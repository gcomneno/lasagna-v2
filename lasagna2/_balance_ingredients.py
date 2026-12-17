"""Private M002-C V2 ingredients and deterministic explicit-plan preparation.

S/P/Q/C are independent adapters over the existing V2 algorithms. Preparation
only composes their contracts: it does not select decisions, search, assemble a
stream, enforce a fidelity specification or attest complete-artifact acceptance.
Source metadata is retained separately from the binary32 values used by P/Q.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import ClassVar

from . import _balance_contracts as bc
from . import core


class NumericInfeasibility(bc.ContractError):
    """Known input-dependent V2 limitation, raised only at qualified checks.

    Other ContractError instances from ingredient operations/output validation
    indicate implementation failures at the evaluator boundary.
    """


def _declaration(name: str, *capabilities: str) -> bc.StrategyDeclaration:
    return bc.StrategyDeclaration(
        name, capabilities, (), bc.StateScope.NONE, bc.StateScope.NONE
    )


def _reals(values: Sequence[float], path: str) -> tuple[float, ...]:
    """Snapshot containers without converting or normalizing their scalars."""
    result = tuple(values)
    for index, value in enumerate(result):
        bc._real(value, f"{path}[{index}]")
    return result


def _samples(values: Sequence[float]) -> tuple[float, ...]:
    result = _reals(values, "samples")
    bc._integer(len(result), "samples.count", 1, bc.MAX_POINTS)
    return result


def _integers(values: Sequence[int], path: str) -> tuple[int, ...]:
    result = tuple(values)
    for index, value in enumerate(result):
        bc._integer(value, f"{path}[{index}]", bc.INT32_MIN, bc.INT32_MAX)
    return result


def _count(values: tuple, expected: int, path: str) -> None:
    bc._tuple(values, path)
    if len(values) != expected:
        raise bc.ContractError("output_count", path, f"expected {expected} values")


def _reset(
    strategy: (
        bc.SegmentationStrategy
        | bc.PredictionStrategy
        | bc.QuantizationStrategy
        | bc.CodingStrategy
    ),
) -> None:
    declaration = strategy.declaration
    bc._record(declaration, bc.StrategyDeclaration, "strategy.declaration")
    declaration.__post_init__()
    if strategy.reset() is not None:
        raise bc.ContractError("reset_output", "strategy.reset", "expected None")


def _spans(spans: tuple[bc.SegmentSpan, ...], count: int) -> None:
    bc._tuple(spans, "segmentation.spans")
    bc._integer(len(spans), "segmentation.count", 1, bc.MAX_SEGMENTS)
    expected = 0
    for span in spans:
        bc._record(span, bc.SegmentSpan, "segmentation.span")
        if span.start_idx != expected or span.end_idx >= count:
            raise bc.ContractError(
                "partition_contiguity",
                "segmentation.spans",
                "expected ordered contiguous spans within samples",
            )
        expected = span.end_idx + 1
    if expected != count:
        raise bc.ContractError(
            "partition_coverage", "segmentation.spans", "expected complete coverage"
        )


@dataclass(frozen=True, slots=True)
class FixedSegmentation:
    segment_length: int
    declaration: ClassVar[bc.StrategyDeclaration] = _declaration(
        "v2-fixed", "inclusive-endpoints", "fixed-length", "short-tail"
    )

    def __post_init__(self) -> None:
        if type(self.segment_length) is not int or self.segment_length <= 0:
            raise bc.ContractError(
                "segment_length",
                "segmentation.segment_length",
                "expected a positive built-in int",
            )

    def reset(self) -> None:
        pass

    def propose(self, samples: Sequence[float]) -> tuple[bc.SegmentSpan, ...]:
        values = _samples(samples)
        spans = tuple(
            bc.SegmentSpan(start, end)
            for start, end in core.segment_series_fixed_length(
                len(values), self.segment_length
            )
        )
        _spans(spans, len(values))
        return spans


@dataclass(frozen=True, slots=True)
class AdaptiveSegmentation:
    """V2 greedy fitting-MSE guide, NOT a reconstruction max-error guarantee.

    Even a failing initial minimum is retained. A final short tail is allowed.
    The declared guide is an input to the legacy function, not another strategy.
    """

    guide_predictor: bc.PredictorId
    min_len: int
    max_len: int
    mse_threshold: float
    declaration: ClassVar[bc.StrategyDeclaration] = _declaration(
        "v2-adaptive",
        "inclusive-endpoints",
        "greedy-fitting-mse",
        "explicit-guide-predictor",
        "minimum-retained",
        "short-tail",
    )

    def __post_init__(self) -> None:
        bc._choice(self.guide_predictor, "segmentation.guide", ("mean", "linear"))
        for name in ("min_len", "max_len"):
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise bc.ContractError(
                    "segment_length",
                    f"segmentation.{name}",
                    "expected a positive built-in int",
                )
        if self.max_len < self.min_len:
            raise bc.ContractError(
                "segment_length", "segmentation.max_len", "expected max_len >= min_len"
            )
        bc._real(self.mse_threshold, "segmentation.mse_threshold")
        if self.mse_threshold < 0:
            raise bc.ContractError(
                "mse_threshold", "segmentation.mse_threshold", "expected MSE >= 0"
            )

    def reset(self) -> None:
        pass

    def propose(self, samples: Sequence[float]) -> tuple[bc.SegmentSpan, ...]:
        values = _samples(samples)
        spans = tuple(
            bc.SegmentSpan(start, end)
            for start, end in core.segment_series_adaptive(
                list(values),
                predictor_type=(0 if self.guide_predictor == "mean" else 1),
                min_len=self.min_len,
                max_len=self.max_len,
                mse_threshold=self.mse_threshold,
            )
        )
        _spans(spans, len(values))
        return spans


def propose_spans(
    samples: Sequence[float], strategy: bc.SegmentationStrategy
) -> tuple[bc.SegmentSpan, ...]:
    """Exercise S and validate its proposed partition without repairing it."""
    values = _samples(samples)
    _reset(strategy)
    spans = strategy.propose(values)
    _spans(spans, len(values))
    return spans


class _V2Prediction:
    def reset(self) -> None:
        pass

    def fit(self, samples: Sequence[float]) -> bc.SourcePredictionParameters:
        values = _samples(samples)
        try:
            mean, slope, intercept, _variance = core.compute_stats(list(values))
        except ValueError as exc:
            # Only the frozen helper's documented numeric-domain diagnostics
            # identify an infeasible plan. An arbitrary ValueError is internal.
            if str(exc) not in (
                "Encoder statistics exceed the supported numeric domain",
                "Encoder statistics must remain finite",
                "Encoder variance must be non-negative",
            ):
                raise
            raise NumericInfeasibility(
                "statistics_domain", "prediction.fit", str(exc)
            ) from exc
        return bc.SourcePredictionParameters(mean, slope, intercept, values[0])


def _prediction_inputs(
    parameters: bc.RepresentedPredictorParameters, sample_count: int
) -> None:
    bc._record(parameters, bc.RepresentedPredictorParameters, "prediction.parameters")
    bc._integer(sample_count, "prediction.sample_count", 1, bc.MAX_SEGMENT_POINTS)


class MeanPrediction(_V2Prediction):
    predictor: bc.PredictorId = "mean"
    declaration = _declaration(
        "v2-mean", "v2-fitting", "all-metadata-and-seed", "represented-mean"
    )

    def predict(
        self, parameters: bc.RepresentedPredictorParameters, sample_count: int
    ) -> tuple[float, ...]:
        _prediction_inputs(parameters, sample_count)
        return _reals(
            core.predict_mean_const(sample_count, parameters.mean), "predictions"
        )


class LinearPrediction(_V2Prediction):
    predictor: bc.PredictorId = "linear"
    declaration = _declaration(
        "v2-linear",
        "v2-fitting",
        "all-metadata-and-seed",
        "segment-local-indices",
        "represented-slope-intercept",
    )

    def predict(
        self, parameters: bc.RepresentedPredictorParameters, sample_count: int
    ) -> tuple[float, ...]:
        _prediction_inputs(parameters, sample_count)
        return _reals(
            core.predict_linear(sample_count, parameters.slope, parameters.intercept),
            "predictions",
        )


def represent_segment_metadata(
    requested: bc.RequestedSegment, source: bc.SourcePredictionParameters
) -> tuple[bc.RepresentedPredictorParameters, float]:
    """Convert every real field, including inactive fields and Q, via V2 L32."""
    bc._record(requested, bc.RequestedSegment, "requested")
    bc._record(source, bc.SourcePredictionParameters, "source")
    source.__post_init__()
    # Classify known representation limits before calling the legacy helper.
    # Unexpected helper failures must remain internal evaluation failures.
    expected = []
    for name, value in (
        ("mean", source.mean),
        ("slope", source.slope),
        ("intercept", source.intercept),
        ("seed", source.seed),
        ("q", requested.requested_q),
    ):
        try:
            represented = struct.unpack("<f", struct.pack("<f", value))[0]
        except (OverflowError, struct.error) as exc:
            raise NumericInfeasibility(
                "binary32", f"metadata.{name}", "expected finite V2 binary32 metadata"
            ) from exc
        if not math.isfinite(represented):
            raise NumericInfeasibility(
                "nonfinite", f"metadata.{name}", "expected a finite numeric value"
            )
        if name == "q" and represented <= 0:
            raise NumericInfeasibility(
                "positive_step", "metadata.q", "V2 quantization step Q must be > 0"
            )
        expected.append(represented)
    entry = core._round_segment_entry_v2(
        core.SegmentEntry(
            requested.span.start_idx,
            requested.span.end_idx,
            0 if requested.predictor == "mean" else 1,
            source.mean,
            source.slope,
            source.intercept,
            requested.requested_q,
            source.seed,
        )
    )
    parameters = bc.RepresentedPredictorParameters(
        entry.mean, entry.slope, entry.intercept, entry.seed_value
    )
    step = entry.quant_step_Q
    bc._real(step, "metadata.q", positive=True)
    if struct.pack(
        "<5d",
        parameters.mean,
        parameters.slope,
        parameters.intercept,
        parameters.seed,
        step,
    ) != struct.pack("<5d", *expected):
        raise bc.ContractError(
            "metadata_postcondition",
            "metadata",
            "expected the checked V2 binary32 conversion",
        )
    return parameters, step


def _ratios(residuals: Sequence[float], step: float) -> None:
    bc._real(step, "quantization.step", positive=True)
    for index, residual in enumerate(residuals):
        ratio = float(residual) / step
        path = f"quantization.residuals[{index}]"
        if not math.isfinite(ratio):
            raise NumericInfeasibility(
                "nonfinite", path, "expected a finite numeric value"
            )
        if not bc.INT32_MIN <= round(ratio) <= bc.INT32_MAX:
            raise NumericInfeasibility(
                "integer_range",
                path,
                "quantized residual must be within signed int32 range",
            )


class ExplicitStepQuantization:
    """Uniform V2 rounding at the supplied step; no statistical Q selection."""

    declaration = _declaration(
        "v2-explicit-step",
        "explicit-represented-step",
        "ties-to-even",
        "signed-int32",
        "multiply-step-reconstruction",
    )

    def reset(self) -> None:
        pass

    def quantize(self, residuals: Sequence[float], *, step: float) -> tuple[int, ...]:
        values = _reals(residuals, "residuals")
        bc._real(step, "quantization.step", positive=True)
        _ratios(values, step)
        return tuple(core._quantize_residuals_at_step(list(values), step))

    def reconstruct(
        self, residuals: Sequence[int], *, step: float
    ) -> tuple[float, ...]:
        values = _integers(residuals, "residuals")
        bc._real(step, "quantization.step", positive=True)
        return _reals(
            tuple(value * step for value in values), "reconstructed.residuals"
        )


class _V2Coding:
    """Only call-local scratch state; each encode/decode starts a fresh block.

    Decoding accepts canonical adapter payloads. Re-encoding checks complete
    consumption without modifying the permissive legacy varint decoder.
    """

    def reset(self) -> None:
        # All cursor/run state lives inside the V2 helper invocation.
        pass

    def _encode(self, values: tuple[int, ...]) -> bytes:
        raise NotImplementedError

    def _decode(self, payload: bc.EncodedResidualPayload) -> Sequence[int]:
        raise NotImplementedError

    def encode(self, residuals: Sequence[int]) -> bc.EncodedResidualPayload:
        values = _integers(residuals, "coding.residuals")
        bc._integer(len(values), "coding.count", 1, bc.MAX_SEGMENT_POINTS)
        return bc.EncodedResidualPayload(len(values), self._encode(values))

    def decode(self, payload: bc.EncodedResidualPayload) -> tuple[int, ...]:
        bc._record(payload, bc.EncodedResidualPayload, "coding.payload")
        values = _integers(self._decode(payload), "coding.decoded")
        _count(values, payload.residual_count, "coding.decoded")
        if self._encode(values) != payload.data:
            raise bc.ContractError(
                "payload_consumption",
                "coding.payload",
                "expected a complete canonical adapter payload",
            )
        return values


def _coding_declaration(name: str) -> bc.StrategyDeclaration:
    return bc.StrategyDeclaration(
        name,
        ("reversible-int32", "canonical-payload", "block-local-reset"),
        ("call-local residual cursor/run",),
        bc.StateScope.BLOCK,
        bc.StateScope.SEGMENT,
    )


class RawCoding(_V2Coding):
    codec: bc.CodecId = "raw"
    declaration = _coding_declaration("v2-raw")

    def _encode(self, values: tuple[int, ...]) -> bytes:
        # Same primitive and layout as encode_timeseries_v2; no raw helper exists.
        return struct.pack(f"<{len(values)}i", *values)

    def _decode(self, payload: bc.EncodedResidualPayload) -> Sequence[int]:
        if len(payload.data) != 4 * payload.residual_count:
            raise bc.ContractError(
                "payload_length", "coding.payload", "expected exactly 4 bytes per int32"
            )
        return struct.unpack(f"<{payload.residual_count}i", payload.data)


class VarintCoding(_V2Coding):
    codec: bc.CodecId = "varint"
    declaration = _coding_declaration("v2-varint")

    def _encode(self, values: tuple[int, ...]) -> bytes:
        return core.encode_int_list_varint(list(values))

    def _decode(self, payload: bc.EncodedResidualPayload) -> Sequence[int]:
        return core.decode_int_list_varint(payload.data, payload.residual_count)


class ZeroRunCoding(_V2Coding):
    codec: bc.CodecId = "zero-run"
    declaration = _coding_declaration("v2-zero-run")

    def _encode(self, values: tuple[int, ...]) -> bytes:
        return core.encode_int_list_zero_run_varint(list(values))

    def _decode(self, payload: bc.EncodedResidualPayload) -> Sequence[int]:
        return core.decode_int_list_zero_run_varint(
            payload.data, payload.residual_count
        )


def prepare_explicit_plan(
    samples: Sequence[float],
    requested: bc.RequestedPlan,
    *,
    predictors: Mapping[bc.PredictorId, bc.PredictionStrategy] | None = None,
    quantizer: bc.QuantizationStrategy | None = None,
) -> bc.ExplicitPlan:
    """Resolve explicit P/Q choices with numerical and operation-output checks.

    Order: fit source -> requested Q -> represent all metadata -> predict from
    represented P -> residuals -> quantize with represented Q -> numerical checks.
    All strategy outputs are exercised and validated, not merely Protocol-tested.
    """
    bc._record(requested, bc.RequestedPlan, "requested")
    values = _samples(samples)
    _count(values, requested.sample_count, "samples")
    if predictors is None:
        predictors = {"mean": MeanPrediction(), "linear": LinearPrediction()}
    if quantizer is None:
        quantizer = ExplicitStepQuantization()
    segments = []
    for decision in requested.segments:
        if decision.predictor not in predictors:
            raise bc.ContractError(
                "missing_strategy", "prediction", "requested predictor is unavailable"
            )
        predictor = predictors[decision.predictor]
        if predictor.predictor != decision.predictor:
            raise bc.ContractError(
                "strategy_identity",
                "prediction",
                "predictor must match explicit choice",
            )
        _reset(predictor)
        _reset(quantizer)
        local = values[decision.span.start_idx : decision.span.end_idx + 1]
        source = predictor.fit(local)
        represented, step = represent_segment_metadata(decision, source)
        predictions = predictor.predict(represented, len(local))
        _count(predictions, len(local), "predictions")
        predictions = _reals(predictions, "predictions")
        expected_predictions = tuple(
            (
                float(represented.mean)
                if decision.predictor == "mean"
                else float(represented.intercept) + float(represented.slope) * index
            )
            for index in range(len(local))
        )
        residuals = _reals(
            tuple(value - pred for value, pred in zip(local, predictions)), "residuals"
        )
        try:
            _ratios(residuals, step)
        except NumericInfeasibility as exc:
            if predictions != expected_predictions:
                # Preserve the numerical diagnostic for direct callers, but
                # never label a bad ingredient prediction as infeasibility.
                violation = exc.violations[0]
                raise bc.ContractError(
                    violation.code, violation.path, violation.message
                ) from exc
            raise
        quantized = quantizer.quantize(residuals, step=step)
        _count(quantized, len(local), "quantized")
        segment = bc.ResolvedSegment(decision, source, represented, step, quantized)
        reconstructed = quantizer.reconstruct(quantized, step=step)
        _count(reconstructed, len(local), "reconstructed.residuals")
        reconstructed = _reals(reconstructed, "reconstructed.residuals")
        _reals(
            tuple(pred + resid for pred, resid in zip(predictions, reconstructed)),
            "reconstructed.samples",
        )
        if predictions != expected_predictions:
            raise bc.ContractError(
                "prediction_postcondition",
                "predictions",
                "expected represented V2 predictions",
            )
        if reconstructed != tuple(value * step for value in quantized):
            raise bc.ContractError(
                "reconstruction_postcondition",
                "reconstructed.residuals",
                "expected integer residual multiplied by represented Q",
            )
        segments.append(segment)
    return bc.ExplicitPlan(requested, tuple(segments))


def prepare_residual_payloads(
    plan: bc.ExplicitPlan,
    *,
    coder: bc.CodingStrategy | None = None,
) -> tuple[bc.EncodedResidualPayload, ...]:
    """Encode separate segment blocks using exactly one explicitly chosen codec.

    There is no framing or artifact. Each payload is decoded independently to
    check reversibility and exact residual counts at this composition boundary.
    """
    bc._record(plan, bc.ExplicitPlan, "plan")
    if coder is None:
        coder = {"raw": RawCoding, "varint": VarintCoding, "zero-run": ZeroRunCoding}[
            plan.codec
        ]()
    if coder.codec != plan.codec:
        raise bc.ContractError(
            "strategy_identity", "coding", "codec must match the global explicit choice"
        )
    payloads = []
    for segment in plan.segments:
        _reset(coder)
        payload = coder.encode(segment.residuals)
        bc._record(payload, bc.EncodedResidualPayload, "coding.payload")
        payload.__post_init__()
        if payload.residual_count != len(segment.residuals):
            raise bc.ContractError(
                "output_count", "coding.payload", "expected one residual per sample"
            )
        _reset(coder)
        decoded = coder.decode(payload)
        _count(decoded, len(segment.residuals), "coding.decoded")
        decoded = _integers(decoded, "coding.decoded")
        if decoded != segment.residuals:
            raise bc.ContractError(
                "residual_roundtrip",
                "coding.decoded",
                "residuals must round-trip exactly",
            )
        payloads.append(payload)
    return tuple(payloads)
