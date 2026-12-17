"""M002-D configuration resolution and immutable requested/effective values."""

import math
from dataclasses import FrozenInstanceError, fields, is_dataclass, replace

import pytest

from lasagna2 import _balance_contracts as bc
from lasagna2 import _balance_ingredients as bi
from lasagna2 import _balance_policy as bp
from lasagna2 import core


def request(**changes):
    return replace(bp.PolicyRequest(0.25, (0.1, 0.5)), **changes)


def rejection(value):
    result = bp.resolve_policy(value)
    assert type(result) is bc.RejectedPlan
    assert result.stage is bc.RejectionStage.CONFIGURATION
    assert len(result.violations) == 1
    return result.violations[0]


def assert_immutable(value):
    if is_dataclass(value):
        assert value.__dataclass_params__.frozen
        assert not hasattr(value, "__dict__")
        for field in fields(value):
            with pytest.raises((FrozenInstanceError, AttributeError)):
                setattr(value, field.name, None)
            assert_immutable(getattr(value, field.name))
    elif type(value) is tuple:
        for child in value:
            assert_immutable(child)
    else:
        assert value is None or type(value) in (str, bool, int, float)
    hash(value)


def test_resolution_preserves_order_controls_and_all_hard_constraints():
    partition = (bc.SegmentSpan(0, 1), bc.SegmentSpan(2, 4))
    original = request(
        segmentation_strategies=("explicit", "v2-adaptive", "v2-fixed"),
        predictors=("linear", "mean"),
        codecs=("zero-run", "raw", "varint"),
        quantization_steps=(0.5, 0.1),
        explicit_partition=partition,
        fixed_segment_length=3,
        adaptive_min_length=2,
        adaptive_max_length=4,
        adaptive_guide_predictor="mean",
        adaptive_mse_threshold=0,
        min_segment_length=2,
        max_segment_length=3,
        max_segments=2,
        mandatory_boundaries=(2,),
        prohibited_boundaries=(4, 1),
        allow_short_final_segment=True,
        max_artifact_bytes=200,
    )
    first = bp.resolve_policy(original)
    assert type(first) is bp.ResolvedPolicy
    assert first == bp.resolve_policy(original)
    assert first.requested is original
    assert first.requested is not first.effective
    assert first.requested.quantization_steps == (0.5, 0.1)
    assert first.effective.quantization_steps == (0.5, 0.10000000149011612)
    assert (
        replace(first.effective, quantization_steps=original.quantization_steps)
        == original
    )
    assert first.effective.explicit_partition == partition
    assert_immutable(first)


@pytest.mark.parametrize("step", (1, 0.1, 2.0**-149, 2.0**-126, (2 - 2**-23) * 2**127))
def test_q_resolution_matches_actual_v2_metadata_conversion(step):
    policy = bp.resolve_policy(request(quantization_steps=(step,)))
    assert type(policy) is bp.ResolvedPolicy
    decision = bc.RequestedSegment(bc.SegmentSpan(0, 0), "mean", step)
    _, represented = bi.represent_segment_metadata(
        decision, bc.SourcePredictionParameters(0, 0, 0, 0)
    )
    assert policy.requested.quantization_steps == (step,)
    assert policy.effective.quantization_steps == (represented,)
    assert math.isfinite(represented) and represented > 0


def test_binary32_collisions_are_retained_without_selecting_or_deduplicating_q():
    steps = (1.99999999, 2.00000001, 2.0, 0.1, 0.100000001)
    result = bp.resolve_policy(request(quantization_steps=steps))
    assert result.requested.quantization_steps == steps
    assert result.effective.quantization_steps == (
        2.0,
        2.0,
        2.0,
        0.10000000149011612,
        0.10000000149011612,
    )
    assert len(result.effective.quantization_steps) == len(steps)


@pytest.mark.parametrize("value", (None, {}, [], (), True, "policy", bp.PolicyRequest))
def test_wrong_configuration_records_are_structured_rejections(value):
    assert rejection(value).code == "record_type"


@pytest.mark.parametrize(
    "field", ("segmentation_strategies", "predictors", "codecs", "quantization_steps")
)
@pytest.mark.parametrize("value", ((), [], None, "mean", {"mean"}))
def test_empty_or_malformed_permission_sets(field, value):
    violation = rejection(request(**{field: value}))
    assert violation.path == f"policy.{field}"
    assert violation.code in ("empty_allowlist", "tuple_type")


@pytest.mark.parametrize(
    "field,value",
    (
        ("segmentation_strategies", ("fixed",)),
        ("segmentation_strategies", ("unknown",)),
        ("segmentation_strategies", ("auto",)),
        ("segmentation_strategies", (True,)),
        ("predictors", ("random-walk",)),
        ("predictors", ("rw",)),
        ("predictors", ("auto",)),
        ("predictors", ("MEAN",)),
        ("codecs", ("auto",)),
        ("codecs", ("per-segment",)),
        ("codecs", (("raw", "varint"),)),
        ("codecs", (True,)),
        ("quantization_strategy", "statistical"),
        ("quantization_strategy", "auto"),
        ("rounding", "half-up"),
        ("rounding", "floor"),
        ("rounding", True),
        ("predictor_selection", "auto"),
        ("codec_selection", "auto"),
        ("codec_scope", "segment"),
        ("codec_scope", "block"),
        ("adaptive_guide_predictor", "random-walk"),
        ("adaptive_guide_predictor", "auto"),
    ),
)
def test_unsupported_strategies_and_controls_have_no_fallback(field, value):
    assert rejection(request(**{field: value})).code == "unsupported_identifier"


@pytest.mark.parametrize(
    "field,value",
    (
        ("segmentation_strategies", ("explicit", "explicit")),
        ("predictors", ("mean", "mean")),
        ("codecs", ("raw", "raw")),
    ),
)
def test_duplicate_strategy_identities_are_rejected(field, value):
    assert rejection(request(**{field: value})).code == "duplicate_identifier"


@pytest.mark.parametrize(
    "value",
    (
        True,
        False,
        None,
        "1",
        0,
        -1,
        math.nan,
        math.inf,
        -math.inf,
        10**400,
        1e100,
        1e-300,
        2**-150,
    ),
)
def test_invalid_or_unrepresentable_q_is_never_replaced(value):
    violation = rejection(request(quantization_steps=(0.5, value, 0.25)))
    assert violation.path == "policy.quantization_steps[1]"
    assert violation.code in (
        "numeric_type",
        "nonfinite",
        "positive_step",
        "q_unrepresentable",
    )


@pytest.mark.parametrize(
    "field",
    (
        "fixed_segment_length",
        "adaptive_min_length",
        "adaptive_max_length",
        "min_segment_length",
        "max_segment_length",
        "max_segments",
    ),
)
@pytest.mark.parametrize(
    "value", (True, False, 0, -1, 1.0, "1", None, math.inf, math.nan)
)
def test_segmentation_limits_require_bounded_builtin_integers(field, value):
    assert rejection(request(**{field: value})).path == f"policy.{field}"


@pytest.mark.parametrize(
    "changes",
    (
        {"min_segment_length": 3, "max_segment_length": 2},
        {"adaptive_min_length": 4, "adaptive_max_length": 3},
        {"max_segment_length": bc.MAX_SEGMENT_POINTS + 1},
        {"fixed_segment_length": bc.MAX_SEGMENT_POINTS + 1},
        {"max_segments": bc.MAX_SEGMENTS + 1},
    ),
)
def test_inverted_or_excessive_segmentation_limits(changes):
    rejection(request(**changes))


@pytest.mark.parametrize("field", ("epsilon", "adaptive_mse_threshold"))
@pytest.mark.parametrize(
    "value", (True, False, None, "0", -0.1, math.nan, math.inf, -math.inf, 10**400)
)
def test_fidelity_and_adaptive_mse_are_finite_nonnegative_numbers(field, value):
    assert rejection(request(**{field: value})).path == f"policy.{field}"


def test_zero_fidelity_and_zero_mse_are_explicit_valid_controls():
    result = bp.resolve_policy(request(epsilon=0, adaptive_mse_threshold=0))
    assert type(result) is bp.ResolvedPolicy
    assert result.requested.epsilon == result.effective.epsilon == 0
    assert result.effective.adaptive_mse_threshold == 0


@pytest.mark.parametrize(
    "value",
    (True, False, 0, -1, 1.0, "1", math.inf, math.nan, core.MAX_INPUT_BYTES + 1),
)
def test_invalid_complete_artifact_limit(value):
    assert (
        rejection(request(max_artifact_bytes=value)).path == "policy.max_artifact_bytes"
    )


@pytest.mark.parametrize(
    "field", ("max_time_seconds", "max_memory_bytes", "threads", "search_budget")
)
@pytest.mark.parametrize(
    "value", (0, 1, False, True, 256 * 1024**2, math.nan, "enforce", ())
)
def test_unimplemented_resource_enforcement_is_explicitly_rejected(field, value):
    assert rejection(request(**{field: value})) == bc.ConstraintViolation(
        "unsupported_resource_enforcement",
        f"policy.{field}",
        "M002-D does not implement enforcement of this resource request",
    )


@pytest.mark.parametrize("field", ("mandatory_boundaries", "prohibited_boundaries"))
@pytest.mark.parametrize(
    "value",
    ([1], (True,), (False,), (1.0,), (0,), (-1,), (bc.MAX_POINTS,), (1, 1), ("1",)),
)
def test_boundary_configuration_types_ranges_and_duplicates(field, value):
    rejection(request(**{field: value}))


def test_contradictory_boundaries_are_configuration_rejection():
    assert (
        rejection(
            request(mandatory_boundaries=(3, 1), prohibited_boundaries=(2, 3))
        ).code
        == "boundary_conflict"
    )


@pytest.mark.parametrize("value", (0, 1, None, "yes", (), []))
def test_short_final_permission_requires_explicit_bool(value):
    assert rejection(request(allow_short_final_segment=value)).code == "boolean_type"


@pytest.mark.parametrize(
    "value",
    (
        (),
        [],
        ((0, 1),),
        (bc.SegmentSpan(1, 2),),
        (bc.SegmentSpan(0, 0), bc.SegmentSpan(2, 3)),
        (bc.SegmentSpan(0, 1), bc.SegmentSpan(1, 2)),
    ),
)
def test_invalid_caller_partitions(value):
    rejection(request(explicit_partition=value))


def test_partition_requires_explicit_strategy_permission():
    violation = rejection(
        request(
            segmentation_strategies=("v2-fixed",),
            explicit_partition=(bc.SegmentSpan(0, 2),),
        )
    )
    assert violation.code == "partition_strategy"


def test_mutable_subclasses_cannot_enter_resolved_configuration():
    class MutableFloat(float):
        pass

    class MutableRequest(bp.PolicyRequest):
        pass

    class MutableTuple(tuple):
        pass

    for candidate in (
        request(epsilon=MutableFloat(0.25)),
        request(quantization_steps=MutableTuple((0.5,))),
        MutableRequest(0.25, (0.5,)),
    ):
        rejection(candidate)


def test_diagnostics_are_deterministic_and_invalid_requests_are_not_mutated():
    invalid = request(predictors=("auto",), epsilon=-1)
    assert bp.resolve_policy(invalid) == bp.resolve_policy(invalid)
    assert rejection(invalid) == bc.ConstraintViolation(
        "unsupported_identifier",
        "policy.predictors[0]",
        "expected one of ('mean', 'linear')",
    )
    assert invalid.predictors == ("auto",) and invalid.epsilon == -1


def test_resolution_never_executes_ingredients_or_optimization(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("resolution executed an ingredient or automatic selection")

    for kind, method in (
        (bi.FixedSegmentation, "propose"),
        (bi.AdaptiveSegmentation, "propose"),
        (bi.MeanPrediction, "fit"),
        (bi.LinearPrediction, "fit"),
        (bi.ExplicitStepQuantization, "quantize"),
        (bi.RawCoding, "encode"),
    ):
        monkeypatch.setattr(kind, method, forbidden)
    monkeypatch.setattr(core, "quantize_residuals", forbidden)
    monkeypatch.setattr(core, "_build_encoding_model", forbidden)
    assert type(bp.resolve_policy(request())) is bp.ResolvedPolicy


@pytest.mark.parametrize("error_type", (RuntimeError, ValueError, TypeError))
def test_unexpected_policy_implementation_failure_is_not_an_infeasibility(
    monkeypatch, error_type
):
    def broken(*args, **kwargs):
        raise error_type("implementation failed")

    monkeypatch.setattr(bp.struct, "pack", broken)
    assert bp.resolve_policy(request()) == bc.EvaluationFailure(
        "policy",
        "internal_evaluation_failure",
        f"unexpected {error_type.__name__} during configuration resolution: implementation failed",
    )
