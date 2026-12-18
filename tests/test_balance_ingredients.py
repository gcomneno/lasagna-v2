"""M002-C parity, numerical boundaries and exercised strategy composition."""

import math
import struct
from dataclasses import FrozenInstanceError, fields, is_dataclass, replace

import pytest

from lasagna2 import _balance_contracts as bc
from lasagna2 import _balance_ingredients as bi
from lasagna2 import core


def request(count, *, predictor="mean", q=1.0, codec="raw"):
    return bc.RequestedPlan(
        count, (bc.RequestedSegment(bc.SegmentSpan(0, count - 1), predictor, q),), codec
    )


def endpoints(spans):
    return [(span.start_idx, span.end_idx) for span in spans]


@pytest.mark.parametrize("count,length", ((1, 1), (1, 8), (7, 3), (6, 3), (5, 1)))
def test_fixed_segmentation_exact_v2_parity(count, length):
    samples = list(range(count))
    strategy = bi.FixedSegmentation(length)
    assert endpoints(bi.propose_spans(samples, strategy)) == (
        core.segment_series_fixed_length(count, length)
    )


@pytest.mark.parametrize("guide,kind", (("mean", 0), ("linear", 1)))
@pytest.mark.parametrize(
    "samples,minimum,maximum,mse",
    (
        ([3.0], 2, 4, 0.0),
        ([0.0] * 7, 3, 3, 0.0),
        ([0.0, 100.0, -100.0, 0.0, 1.0], 2, 4, 0.0),
        ([0.0, 1.0, 2.0, 10.0, 10.0, 11.0], 2, 4, 0.25),
        ([0.0, 1.0, 2.0, 10.0, 10.0, 11.0], 2, 4, 100.0),
    ),
)
def test_adaptive_segmentation_exact_v2_parity(
    guide, kind, samples, minimum, maximum, mse
):
    strategy = bi.AdaptiveSegmentation(guide, minimum, maximum, mse)
    assert endpoints(
        bi.propose_spans(samples, strategy)
    ) == core.segment_series_adaptive(samples, kind, minimum, maximum, mse)
    assert (strategy.guide_predictor, strategy.mse_threshold) == (guide, mse)
    assert "greedy-fitting-mse" in strategy.declaration.capabilities


def test_adaptive_minimum_is_retained_and_short_tail_is_not_repaired():
    strategy = bi.AdaptiveSegmentation("mean", 2, 4, 0.0)
    assert endpoints(strategy.propose([0.0, 100.0, 0.0])) == [(0, 1), (2, 2)]
    # MSE of the retained minimum is 2500, despite the requested guide threshold 0.
    assert strategy.mse_threshold == 0
    assert endpoints(bi.AdaptiveSegmentation("mean", 3, 3, 0).propose([0] * 7)) == [
        (0, 2),
        (3, 5),
        (6, 6),
    ]


def test_adaptive_mse_is_inclusive_and_guide_changes_boundaries():
    samples = [0.0, 2.0, 4.0]
    assert endpoints(bi.AdaptiveSegmentation("mean", 1, 3, 1).propose(samples)) == [
        (0, 1),
        (2, 2),
    ]
    assert endpoints(bi.AdaptiveSegmentation("mean", 1, 3, 0).propose(samples)) == [
        (0, 0),
        (1, 1),
        (2, 2),
    ]
    assert endpoints(bi.AdaptiveSegmentation("linear", 1, 3, 0).propose(samples)) == [
        (0, 2)
    ]


@pytest.mark.parametrize(
    "factory",
    (
        lambda: bi.FixedSegmentation(True),
        lambda: bi.FixedSegmentation(1.0),
        lambda: bi.FixedSegmentation(0),
        lambda: bi.FixedSegmentation(-1),
        lambda: bi.AdaptiveSegmentation("auto", 1, 2, 0),
        lambda: bi.AdaptiveSegmentation("rw", 1, 2, 0),
        lambda: bi.AdaptiveSegmentation("mean", True, 2, 0),
        lambda: bi.AdaptiveSegmentation("mean", 1, 2.0, 0),
        lambda: bi.AdaptiveSegmentation("mean", 0, 2, 0),
        lambda: bi.AdaptiveSegmentation("mean", 3, 2, 0),
        lambda: bi.AdaptiveSegmentation("mean", 1, 2, -1),
        lambda: bi.AdaptiveSegmentation("mean", 1, 2, True),
        lambda: bi.AdaptiveSegmentation("mean", 1, 2, math.nan),
        lambda: bi.AdaptiveSegmentation("mean", 1, 2, math.inf),
    ),
)
def test_segmentation_controls_reject_invalid_types_and_values(factory):
    with pytest.raises(ValueError):
        factory()


@pytest.mark.parametrize("kind", (bi.MeanPrediction, bi.LinearPrediction))
@pytest.mark.parametrize("samples", ([7.25], [0.1, 2.3, -1.7, 4.9], [9, 7, 5]))
def test_prediction_fitting_retains_all_v2_metadata(kind, samples):
    predictor = kind()
    source = predictor.fit(samples)
    mean, slope, intercept, _ = core.compute_stats(samples)
    assert source == bc.SourcePredictionParameters(mean, slope, intercept, samples[0])
    decision = request(len(samples), predictor=predictor.predictor).segments[0]
    represented, _step = bi.represent_segment_metadata(decision, source)
    if predictor.predictor == "mean":
        expected = core.predict_mean_const(len(samples), represented.mean)
        assert source.slope == slope  # Inactive, but never discarded.
    else:
        expected = core.predict_linear(
            len(samples), represented.slope, represented.intercept
        )
        assert source.mean == mean
    assert predictor.predict(represented, len(samples)) == tuple(expected)


def test_linear_coordinates_restart_at_each_explicit_segment():
    decisions = (
        bc.RequestedSegment(bc.SegmentSpan(0, 1), "linear", 1),
        bc.RequestedSegment(bc.SegmentSpan(2, 4), "linear", 1),
    )
    plan = bi.prepare_explicit_plan(
        [100, 103, 10, 12, 14], bc.RequestedPlan(5, decisions, "raw")
    )
    assert plan.segments[0].source.intercept == 100
    assert plan.segments[1].source.intercept == 10
    assert plan.segments[1].source.slope == 2
    assert plan.segments[1].residuals == (0, 0, 0)


@pytest.mark.parametrize("predictor", ("mean", "linear"))
def test_source_and_represented_metadata_are_distinct_with_inactive_fields(predictor):
    source = bc.SourcePredictionParameters(
        1.00000001, 0.100000001, 2.00000001, 3.00000001
    )
    decision = request(2, predictor=predictor, q=0.100000001).segments[0]
    represented, step = bi.represent_segment_metadata(decision, source)
    legacy = core._round_segment_entry_v2(
        core.SegmentEntry(
            0,
            1,
            0 if predictor == "mean" else 1,
            source.mean,
            source.slope,
            source.intercept,
            decision.requested_q,
            source.seed,
        )
    )
    assert represented == bc.RepresentedPredictorParameters(
        legacy.mean, legacy.slope, legacy.intercept, legacy.seed_value
    )
    for field in fields(source):
        assert getattr(source, field.name) != getattr(represented, field.name)
    assert type(source) is bc.SourcePredictionParameters
    assert type(represented) is bc.RepresentedPredictorParameters
    assert step == legacy.quant_step_Q != decision.requested_q


def test_signed_zero_and_non_q_underflow_preserve_wire_signs():
    source = bc.SourcePredictionParameters(-0.0, -1e-300, 1e-300, -0.0)
    represented, step = bi.represent_segment_metadata(request(1).segments[0], source)
    assert step == 1
    assert struct.pack(
        "<4f",
        represented.mean,
        represented.slope,
        represented.intercept,
        represented.seed,
    ) == (struct.pack("<4I", 0x80000000, 0x80000000, 0, 0x80000000))
    plan = bi.prepare_explicit_plan([-0.0], request(1))
    assert math.copysign(1, plan.segments[0].source.seed) == -1
    assert math.copysign(1, plan.segments[0].represented.seed) == -1


@pytest.mark.parametrize("field", ("mean", "slope", "intercept", "seed", "q"))
def test_binary32_overflow_rejected_even_for_inactive_metadata(field):
    source = bc.SourcePredictionParameters(0, 0, 0, 0)
    decision = request(1, q=1e39 if field == "q" else 1).segments[0]
    if field != "q":
        source = replace(source, **{field: 1e39})
    with pytest.raises(ValueError, match="representable|finite"):
        bi.represent_segment_metadata(decision, source)


def test_positive_binary32_subnormal_step_is_accepted():
    step = 2.0**-149
    plan = bi.prepare_explicit_plan([0.0, 2 * step], request(2, q=step))
    segment = plan.segments[0]
    assert segment.represented_q == step
    assert segment.represented.mean == step
    assert segment.residuals == (-1, 1)


@pytest.mark.parametrize("q", (1e-300, 2.0**-150))
def test_q_underflow_to_zero_is_rejected(q):
    with pytest.raises(ValueError, match="step Q"):
        bi.prepare_explicit_plan([0], request(1, q=q))


class FixturePrediction:
    """Independent contract implementation; no concrete adapter inheritance."""

    predictor = "mean"
    declaration = bc.StrategyDeclaration(
        "fixture-p", ("fixture",), (), bc.StateScope.NONE, bc.StateScope.NONE
    )

    def __init__(self, *, source=None, predictions=None, events=None):
        self.source = (
            source if source is not None else bc.SourcePredictionParameters(0, 0, 0, 0)
        )
        self.predictions = predictions
        self.events = events

    def reset(self):
        pass

    def fit(self, samples):
        if self.events is not None:
            self.events.append(("fit", samples))
        return self.source

    def predict(self, parameters, sample_count):
        assert type(parameters) is bc.RepresentedPredictorParameters
        if self.events is not None:
            self.events.append(("predict", parameters))
        return (
            (parameters.mean,) * sample_count
            if self.predictions is None
            else self.predictions
        )


def test_represented_step_changes_quantization_and_is_passed_to_both_q_operations():
    events = []

    class ObservedQuantizer:
        declaration = bi.ExplicitStepQuantization.declaration

        def reset(self):
            pass

        def quantize(self, residuals, *, step):
            events.append(("quantize", residuals, step))
            return tuple(core._quantize_residuals_at_step(list(residuals), step))

        def reconstruct(self, residuals, *, step):
            events.append(("reconstruct", residuals, step))
            return tuple(value * step for value in residuals)

    plan = bi.prepare_explicit_plan(
        [1.0],
        request(1, q=2.00000001),
        predictors={"mean": FixturePrediction()},
        quantizer=ObservedQuantizer(),
    )
    assert core._quantize_residuals_at_step([1.0], 2.00000001) == [0]
    assert plan.segments[0].represented_q == 2.0
    # At exactly 0.5 ties-to-even still gives 0; choose a request just below 2.
    plan = bi.prepare_explicit_plan(
        [1.0],
        request(1, q=1.99999999),
        predictors={"mean": FixturePrediction()},
        quantizer=ObservedQuantizer(),
    )
    assert core._quantize_residuals_at_step([1.0], 1.99999999) == [1]
    assert plan.segments[0].residuals == (0,)
    assert [event[0] for event in events] == ["quantize", "reconstruct"] * 2
    assert all(event[2] == 2.0 for event in events)


def test_predictions_use_represented_parameters_before_residual_computation(
    monkeypatch,
):
    events = []
    legacy_round = core._round_segment_entry_v2

    def represent(entry):
        events.append(("represent", entry.quant_step_Q))
        return legacy_round(entry)

    monkeypatch.setattr(core, "_round_segment_entry_v2", represent)
    predictor = FixturePrediction(
        source=bc.SourcePredictionParameters(
            1.00000001, 0.100000001, 2.00000001, 3.00000001
        ),
        events=events,
    )
    segment = bi.prepare_explicit_plan(
        [1.00000001], request(1, q=2.0**-30), predictors={"mean": predictor}
    ).segments[0]
    assert segment.source is predictor.source
    assert segment.source.mean == 1.00000001 and segment.represented.mean == 1.0
    assert segment.residuals == (11,)  # Source-parameter prediction would give zero.
    assert [event[0] for event in events] == ["fit", "represent", "predict"]
    assert events[1][1] == segment.requested.requested_q
    assert events[2][1] == segment.represented


def test_explicit_step_ties_to_even_and_int32_endpoints():
    q = bi.ExplicitStepQuantization()
    values = (-2.5, -1.5, -0.5, 0.5, 1.5, 2.5)
    assert q.quantize(values, step=1) == (-2, -2, 0, 0, 2, 2)
    assert q.reconstruct((-2, 2), step=0.5) == (-1.0, 1.0)
    assert q.quantize((bc.INT32_MIN, bc.INT32_MAX), step=1) == (
        bc.INT32_MIN,
        bc.INT32_MAX,
    )
    plan = bi.prepare_explicit_plan(
        [bc.INT32_MIN, bc.INT32_MAX],
        request(2),
        predictors={"mean": FixturePrediction()},
    )
    assert plan.segments[0].residuals == (bc.INT32_MIN, bc.INT32_MAX)


@pytest.mark.parametrize("residual", (bc.INT32_MIN - 1, bc.INT32_MAX + 1, 1e308))
def test_explicit_quantization_overflow_rejected(residual):
    with pytest.raises(ValueError):
        bi.ExplicitStepQuantization().quantize([residual], step=2.0**-149)


@pytest.mark.parametrize("residual", (bc.INT32_MIN - 1, bc.INT32_MAX + 1))
def test_explicit_quantization_int32_overflow_at_unit_step(residual):
    with pytest.raises(ValueError, match="int32"):
        bi.ExplicitStepQuantization().quantize([residual], step=1)


@pytest.mark.parametrize(
    "value", (True, False, "1", None, math.nan, math.inf, -math.inf, 10**400)
)
def test_invalid_sample_and_residual_types_are_rejected(value):
    for operation in (
        lambda: bi.FixedSegmentation(2).propose([value]),
        lambda: bi.AdaptiveSegmentation("mean", 1, 2, 1).propose([value]),
        lambda: bi.MeanPrediction().fit([value]),
        lambda: bi.LinearPrediction().fit([value]),
        lambda: bi.ExplicitStepQuantization().quantize([value], step=1),
        lambda: bi.prepare_explicit_plan([value], request(1)),
    ):
        with pytest.raises(ValueError):
            operation()


@pytest.mark.parametrize(
    "step", (True, False, "1", None, 0, -1, math.nan, math.inf, -math.inf)
)
def test_quantizer_rejects_invalid_steps(step):
    for method in ("quantize", "reconstruct"):
        with pytest.raises(ValueError):
            getattr(bi.ExplicitStepQuantization(), method)((0,), step=step)


@pytest.mark.parametrize("kind", (bi.RawCoding, bi.VarintCoding, bi.ZeroRunCoding))
@pytest.mark.parametrize(
    "values",
    ((0,), (0, 0), (0, 0, 0), (bc.INT32_MIN, bc.INT32_MAX, -64, 64, -1, 0, 0, 0, 1)),
)
def test_codec_bytes_match_v2_helpers_and_decode_exactly(kind, values):
    coder = kind()
    if coder.codec == "raw":
        expected = struct.pack(f"<{len(values)}i", *values)
    elif coder.codec == "varint":
        expected = core.encode_int_list_varint(list(values))
    else:
        expected = core.encode_int_list_zero_run_varint(list(values))
    payload = coder.encode(values)
    assert payload.data == expected
    assert payload.residual_count == len(values)
    assert coder.decode(payload) == values
    coder.reset()
    assert coder.encode(values) == payload


@pytest.mark.parametrize(
    "length,expected", ((1, b"\x01"), (2, b"\x01\x01"), (3, b"\x00\x03"))
)
def test_zero_run_threshold_exact_bytes(length, expected):
    assert bi.ZeroRunCoding().encode([0] * length).data == expected


@pytest.mark.parametrize("kind", (bi.RawCoding, bi.VarintCoding, bi.ZeroRunCoding))
@pytest.mark.parametrize(
    "value", (True, False, 1.0, 1.5, "1", None, bc.INT32_MIN - 1, bc.INT32_MAX + 1)
)
def test_coders_validate_actual_integer_domain_before_legacy_calls(
    kind, value, monkeypatch
):
    def forbidden(*args):
        pytest.fail("legacy helper called before validating integer input")

    monkeypatch.setattr(core, "encode_int_list_varint", forbidden)
    monkeypatch.setattr(core, "encode_int_list_zero_run_varint", forbidden)
    monkeypatch.setattr(bi.struct, "pack", forbidden)
    with pytest.raises(ValueError):
        kind().encode([value])


@pytest.mark.parametrize("kind", (bi.RawCoding, bi.VarintCoding, bi.ZeroRunCoding))
def test_block_local_reset_and_no_cross_segment_zero_runs(kind):
    decisions = tuple(
        bc.RequestedSegment(bc.SegmentSpan(start, end), "mean", 1)
        for start, end in ((0, 1), (2, 2), (3, 5))
    )
    plan = bi.prepare_explicit_plan([0] * 6, bc.RequestedPlan(6, decisions, kind.codec))
    coder = kind()
    payloads = bi.prepare_residual_payloads(plan, coder=coder)
    assert tuple(p.residual_count for p in payloads) == (2, 1, 3)
    assert tuple(coder.decode(p) for p in payloads) == ((0, 0), (0,), (0, 0, 0))
    for payload, segment in zip(payloads, plan.segments):
        assert payload == kind().encode(segment.residuals)
    if kind.codec == "zero-run":
        assert tuple(p.data for p in payloads) == (b"\x01\x01", b"\x01", b"\x00\x03")
        assert b"".join(p.data for p in payloads) != coder.encode([0] * 6).data
    coder.encode([1, 0, 0, 0, -1])
    assert bi.prepare_residual_payloads(plan, coder=coder) == payloads


@pytest.mark.parametrize("kind", (bi.RawCoding, bi.VarintCoding, bi.ZeroRunCoding))
def test_decoder_rejects_wrong_count_truncation_and_trailing_bytes(kind):
    coder = kind()
    payload = coder.encode((1, -64, 0, 0, 0))
    for invalid in (
        replace(payload, residual_count=4),
        replace(payload, residual_count=6),
        replace(payload, data=payload.data[:-1]),
        replace(payload, data=payload.data + b"\x01"),
    ):
        with pytest.raises(ValueError):
            coder.decode(invalid)


def test_adapter_strictness_does_not_change_legacy_varint_permissiveness():
    assert core.decode_int_list_varint(b"\x00\x00", 1) == [0]
    with pytest.raises(ValueError, match="payload_consumption"):
        bi.VarintCoding().decode(bc.EncodedResidualPayload(1, b"\x00\x00"))


@pytest.mark.parametrize("kind", (bi.VarintCoding, bi.ZeroRunCoding))
def test_decoded_integer_outside_int32_is_rejected(kind):
    token = 2**32 + (1 if kind.codec == "zero-run" else 0)
    with pytest.raises(ValueError, match="integer_range"):
        kind().decode(bc.EncodedResidualPayload(1, core._encode_varint(token)))


@pytest.mark.parametrize("output", ((), (0.0,), (0.0,) * 3, [0.0, 0.0]))
def test_wrong_predictor_output_lengths_and_container_are_rejected(output):
    predictor = FixturePrediction(predictions=output)
    with pytest.raises(ValueError):
        bi.prepare_explicit_plan([0, 0], request(2), predictors={"mean": predictor})


@pytest.mark.parametrize("method", ("quantize", "reconstruct"))
@pytest.mark.parametrize("output", ((), (0,), (0, 0, 0), [0, 0]))
def test_wrong_quantizer_output_lengths_and_container_are_rejected(method, output):
    class BrokenQuantizer(bi.ExplicitStepQuantization):
        pass

    setattr(BrokenQuantizer, method, lambda self, residuals, *, step: output)
    with pytest.raises(ValueError):
        bi.prepare_explicit_plan([0, 0], request(2), quantizer=BrokenQuantizer())


@pytest.mark.parametrize("predictions", ((math.inf,), (math.nan,), (True,), ("1",)))
def test_composition_rejects_invalid_prediction_values(predictions):
    with pytest.raises(ValueError):
        bi.prepare_explicit_plan(
            [0],
            request(1),
            predictors={"mean": FixturePrediction(predictions=predictions)},
        )


def test_nonfinite_residual_and_residual_over_q_rejected_before_custom_quantizer():
    class NeverQuantize(bi.ExplicitStepQuantization):
        def quantize(self, residuals, *, step):
            pytest.fail("invalid residual reached quantizer")

    with pytest.raises(ValueError, match="nonfinite"):
        bi.prepare_explicit_plan(
            [1e308],
            request(1),
            predictors={"mean": FixturePrediction(predictions=(-1e308,))},
            quantizer=NeverQuantize(),
        )
    # A finite residual with binary32 subnormal Q can overflow residual/Q.
    with pytest.raises(ValueError, match="nonfinite"):
        bi.prepare_explicit_plan(
            [1e308],
            request(1, q=2.0**-149),
            predictors={"mean": FixturePrediction()},
            quantizer=NeverQuantize(),
        )


@pytest.mark.parametrize("output", ((math.inf,), (math.nan,), (True,)))
def test_invalid_reconstruction_values_rejected(output):
    class BadReconstruction(bi.ExplicitStepQuantization):
        def reconstruct(self, residuals, *, step):
            return output

    with pytest.raises(ValueError):
        bi.prepare_explicit_plan([0], request(1), quantizer=BadReconstruction())


def test_nonfinite_final_addition_and_direct_reconstruction_rejected():
    class HugeReconstruction(bi.ExplicitStepQuantization):
        def reconstruct(self, residuals, *, step):
            return (1e308,)

    with pytest.raises(ValueError, match="reconstructed.samples"):
        bi.prepare_explicit_plan(
            [1e308],
            request(1),
            quantizer=HugeReconstruction(),
            predictors={"mean": FixturePrediction(predictions=(1e308,))},
        )
    with pytest.raises(ValueError):
        bi.ExplicitStepQuantization().reconstruct((2,), step=1e308)


@pytest.mark.parametrize("output", ((True,), (1.0,), (bc.INT32_MAX + 1,)))
def test_composition_validates_custom_quantizer_integer_domain(output):
    class BadQuantization(bi.ExplicitStepQuantization):
        def quantize(self, residuals, *, step):
            return output

    with pytest.raises(ValueError):
        bi.prepare_explicit_plan([0], request(1), quantizer=BadQuantization())


@pytest.mark.parametrize(
    "spans",
    (
        (),
        (bc.SegmentSpan(1, 1),),
        (bc.SegmentSpan(0, 0),),
        (bc.SegmentSpan(0, 0), bc.SegmentSpan(0, 1)),
        (bc.SegmentSpan(0, 2),),
        [bc.SegmentSpan(0, 1)],
        ((0, 1),),
    ),
)
def test_substitute_segmentation_partition_is_validated_without_repair(spans):
    class Segmenter:
        declaration = bi.FixedSegmentation.declaration

        def reset(self):
            pass

        def propose(self, samples):
            return spans

    with pytest.raises(ValueError):
        bi.propose_spans([0, 0], Segmenter())


def test_mixed_explicit_p_and_q_preparation_is_deterministic_and_deeply_immutable():
    samples = [0.1, 0.3, 5, 7, 9]
    decisions = (
        bc.RequestedSegment(bc.SegmentSpan(0, 1), "mean", 0.1),
        bc.RequestedSegment(bc.SegmentSpan(2, 4), "linear", 0.25),
    )
    requested = bc.RequestedPlan(5, decisions, "varint")
    first = bi.prepare_explicit_plan(samples, requested)
    second = bi.prepare_explicit_plan(samples, requested)
    assert first == second
    assert tuple(s.represented_q for s in first.segments) == (
        struct.unpack("<f", struct.pack("<f", 0.1))[0],
        0.25,
    )
    assert tuple(s.residuals for s in first.segments) == ((-1, 1), (0, 0, 0))
    payloads = bi.prepare_residual_payloads(first)
    assert payloads == bi.prepare_residual_payloads(second)

    def immutable(value):
        if is_dataclass(value):
            assert value.__dataclass_params__.frozen
            assert not hasattr(value, "__dict__")
            for field in fields(value):
                with pytest.raises((FrozenInstanceError, AttributeError)):
                    setattr(value, field.name, None)
                immutable(getattr(value, field.name))
        elif type(value) is tuple:
            for item in value:
                immutable(item)
        else:
            assert type(value) in (str, int, float, bytes)
        hash(value)

    immutable(first)
    immutable(payloads)
    samples[:] = [99]
    assert first == second


def test_all_four_contracts_are_substitutable_through_actual_operations():
    resets = []

    class Segmenter:
        declaration = bi.FixedSegmentation.declaration

        def reset(self):
            resets.append("s")

        def propose(self, samples):
            assert samples == (0, 0, 0, 0)
            return (bc.SegmentSpan(0, 1), bc.SegmentSpan(2, 3))

    class Predictor(FixturePrediction):
        def reset(self):
            resets.append("p")

    class Quantizer:
        declaration = bi.ExplicitStepQuantization.declaration

        def reset(self):
            resets.append("q")

        def quantize(self, residuals, *, step):
            assert residuals == (0, 0) and step == 0.5
            return (0, 0)

        def reconstruct(self, residuals, *, step):
            assert residuals == (0, 0) and step == 0.5
            return (0.0, 0.0)

    class Coder:
        codec = "raw"
        declaration = bi.RawCoding.declaration

        def reset(self):
            resets.append("c")

        def encode(self, residuals):
            assert residuals == (0, 0)
            return bc.EncodedResidualPayload(2, b"\0" * 8)

        def decode(self, payload):
            assert payload.data == b"\0" * 8 and payload.residual_count == 2
            return (0, 0)

    spans = bi.propose_spans([0] * 4, Segmenter())
    requested = bc.RequestedPlan(
        4, tuple(bc.RequestedSegment(span, "mean", 0.5) for span in spans), "raw"
    )
    plan = bi.prepare_explicit_plan(
        [0] * 4, requested, predictors={"mean": Predictor()}, quantizer=Quantizer()
    )
    assert plan == bi.prepare_explicit_plan([0] * 4, requested)
    assert bi.prepare_residual_payloads(
        plan, coder=Coder()
    ) == bi.prepare_residual_payloads(plan)
    assert resets == ["s", "p", "q", "p", "q", "c", "c", "c", "c"]


@pytest.mark.parametrize(
    "fault",
    (
        "payload_type",
        "encode_count",
        "decode_count",
        "decode_type",
        "decode_domain",
        "decode_values",
    ),
)
def test_substitute_coder_results_are_validated_at_composition_boundary(fault):
    class Coder:
        codec = "raw"
        declaration = bi.RawCoding.declaration

        def reset(self):
            pass

        def encode(self, residuals):
            if fault == "payload_type":
                return b"x"
            return bc.EncodedResidualPayload(1 if fault == "encode_count" else 2, b"x")

        def decode(self, payload):
            return {
                "decode_count": (0,),
                "decode_type": [0, 0],
                "decode_domain": (False, 0),
                "decode_values": (1, 0),
            }[fault]

    plan = bi.prepare_explicit_plan([0, 0], request(2))
    with pytest.raises(ValueError):
        bi.prepare_residual_payloads(plan, coder=Coder())


def test_global_codec_identity_and_predictor_identity_cannot_be_substituted():
    plan = bi.prepare_explicit_plan([0], request(1))
    with pytest.raises(ValueError, match="strategy_identity"):
        bi.prepare_residual_payloads(plan, coder=bi.VarintCoding())
    with pytest.raises(ValueError, match="strategy_identity"):
        bi.prepare_explicit_plan(
            [0], request(1), predictors={"mean": bi.LinearPrediction()}
        )
    with pytest.raises(ValueError, match="missing_strategy"):
        bi.prepare_explicit_plan([0], request(1), predictors={})


@pytest.mark.parametrize("samples", ([], [0], [0, 0, 0]))
def test_preparation_requires_exact_sample_count(samples):
    with pytest.raises(ValueError):
        bi.prepare_explicit_plan(samples, request(2))


@pytest.mark.parametrize("kind", (bi.RawCoding, bi.VarintCoding, bi.ZeroRunCoding))
def test_coders_reject_empty_blocks(kind):
    with pytest.raises(ValueError):
        kind().encode(())


def test_no_mutable_numeric_subclasses_or_source_records_are_accepted():
    class MutableInt(int):
        pass

    class MutableFloat(float):
        pass

    for value in (MutableInt(1), MutableFloat(1)):
        with pytest.raises(ValueError, match="numeric_type"):
            bi.prepare_explicit_plan([value], request(1))
        with pytest.raises(ValueError, match="integer_type"):
            bi.VarintCoding().encode([value])
    for source in ((0, 0, 0, 0), bc.RepresentedPredictorParameters(0, 0, 0, 0)):
        with pytest.raises(ValueError, match="record_type"):
            bi.prepare_explicit_plan(
                [0], request(1), predictors={"mean": FixturePrediction(source=source)}
            )


def test_protocol_membership_cannot_hide_incompatible_operation_signatures():
    class WrongSignature(FixturePrediction):
        def fit(self):
            return self.source

    predictor = WrongSignature()
    assert isinstance(predictor, bc.PredictionStrategy)
    with pytest.raises(TypeError):
        bi.prepare_explicit_plan([0], request(1), predictors={"mean": predictor})


def test_preparation_does_not_invoke_statistical_or_automatic_selection(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("preparation invoked automatic model or Q selection")

    monkeypatch.setattr(core, "quantize_residuals", forbidden)
    monkeypatch.setattr(core, "_build_encoding_model", forbidden)
    plan = bi.prepare_explicit_plan([0, 1, 2], request(3, predictor="linear", q=0.25))
    assert plan.segments[0].residuals == (0, 0, 0)
    assert bi.prepare_residual_payloads(plan)[0].data == b"\0" * 12


def test_protocol_presence_does_not_certify_operation_signatures():
    class WrongSignature:
        declaration = bi.FixedSegmentation(2).declaration

        def reset(self):
            pass

        def propose(self):
            return (bc.SegmentSpan(0, 1),)

    strategy = WrongSignature()
    assert isinstance(strategy, bc.SegmentationStrategy)
    with pytest.raises(TypeError):
        bi.propose_spans([1, 2], strategy)


@pytest.mark.parametrize("samples", ([1e100], [-1e10, 1e10]))
def test_known_representation_limits_are_structured_contract_rejections(samples):
    plan = bc.RequestedPlan(
        len(samples),
        (
            bc.RequestedSegment(
                bc.SegmentSpan(0, len(samples) - 1),
                "mean",
                1,
            ),
        ),
        "raw",
    )
    with pytest.raises(bc.ContractError):
        bi.prepare_explicit_plan(samples, plan)


@pytest.mark.parametrize("samples", ([0, 1e200, -1e200], [1e308, 1e308]))
def test_fitting_numeric_domain_rejections_are_structured(samples):
    with pytest.raises(bc.ContractError, match="statistics_domain"):
        bi.prepare_explicit_plan(samples, request(len(samples)))


def test_unexpected_fitting_value_error_is_not_numeric_infeasibility(monkeypatch):
    def broken(_):
        raise ValueError("unexpected fitting implementation failure")

    monkeypatch.setattr(core, "compute_stats", broken)
    with pytest.raises(ValueError, match="unexpected fitting") as caught:
        bi.prepare_explicit_plan([0], request(1))
    assert type(caught.value) is ValueError
