"""M002-D independent constraint checks on small deterministic explicit plans."""

import math
from dataclasses import FrozenInstanceError, replace

import pytest

from lasagna2 import _balance_contracts as bc
from lasagna2 import _balance_ingredients as bi
from lasagna2 import _balance_policy as bp
from lasagna2 import _balance_specification as bs
from lasagna2 import core


def policy(**changes):
    result = bp.resolve_policy(replace(bp.PolicyRequest(0.25, (0.25, 0.5)), **changes))
    assert type(result) is bp.ResolvedPolicy
    return result


def source(samples, resolved=None, **metadata):
    result = bs.check_preliminary(
        samples, policy() if resolved is None else resolved, **metadata
    )
    assert type(result) is bs.ValidatedInput
    return result


def requested(lengths=(2, 2), *, predictors=None, steps=None, codec="raw"):
    segments = []
    start = 0
    for index, length in enumerate(lengths):
        segments.append(
            bc.RequestedSegment(
                bc.SegmentSpan(start, start + length - 1),
                "mean" if predictors is None else predictors[index],
                0.25 if steps is None else steps[index],
            )
        )
        start += length
    return bc.RequestedPlan(start, tuple(segments), codec)


def codes(result, stage=bc.RejectionStage.PLAN):
    assert type(result) is bc.RejectedPlan
    assert result.stage is stage
    return tuple(v.code for v in result.violations)


def observed(count):
    return bc.CostEvidence(bc.CostKind.OBSERVED_ARTIFACT, count, "artifact")


def zero_model(request, residuals):
    return bc.ExplicitPlan(
        request,
        tuple(
            bc.ResolvedSegment(
                segment,
                bc.SourcePredictionParameters(0, 0, 0, 0),
                bc.RepresentedPredictorParameters(0, 0, 0, 0),
                segment.requested_q,
                block,
            )
            for segment, block in zip(request.segments, residuals)
        ),
    )


def test_preliminary_values_and_metadata_snapshot_is_immutable_and_deterministic():
    samples = [1, 0.1, -3]
    resolved = policy()
    first = source(samples, resolved, dt=0.125, t0="2026-01-01", unit="µm")
    assert first == source(samples, resolved, dt=0.125, t0="2026-01-01", unit="µm")
    assert first.samples == (1, 0.1, -3)
    assert type(first.samples[0]) is int
    assert first.dt == 0.125 and first.unit == "µm"
    samples[:] = [99]
    assert first.samples == (1, 0.1, -3)
    with pytest.raises(FrozenInstanceError):
        first.dt = 2
    hash(first)


@pytest.mark.parametrize(
    "value",
    (
        None,
        {},
        "12",
        iter((1, 2)),
        [],
        [True],
        [False],
        [None],
        ["1"],
        [math.nan],
        [math.inf],
        [-math.inf],
        [10**400],
    ),
)
def test_invalid_input_samples_are_preliminary_configuration_rejections(value):
    codes(bs.check_preliminary(value, policy()), bc.RejectionStage.CONFIGURATION)


@pytest.mark.parametrize(
    "field,value",
    (
        ("dt", True),
        ("dt", False),
        ("dt", 0),
        ("dt", -1),
        ("dt", math.inf),
        ("dt", math.nan),
        ("dt", "1"),
        ("t0", None),
        ("t0", 123),
        ("t0", ""),
        ("unit", {}),
        ("unit", True),
        ("unit", ""),
        ("unit", "\ud800"),
        ("t0", "a" * (core.MAX_CONTEXT_BYTES + 1)),
        ("unit", "µ" * (core.MAX_CONTEXT_BYTES // 2)),
    ),
)
def test_invalid_input_metadata(field, value):
    codes(
        bs.check_preliminary([0], policy(), **{field: value}),
        bc.RejectionStage.CONFIGURATION,
    )


def test_combined_context_limit_is_checked_not_just_individual_fields():
    text = "a" * (core.MAX_CONTEXT_BYTES // 2)
    result = bs.check_preliminary([0], policy(), t0=text, unit=text)
    assert codes(result, bc.RejectionStage.CONFIGURATION) == ("metadata_size",)
    assert result.violations[0].path == "input.context"


def test_structural_sample_ceiling_without_large_fixture(monkeypatch):
    monkeypatch.setattr(bc, "MAX_POINTS", 2)
    assert codes(
        bs.check_preliminary([0, 0, 0], policy()), bc.RejectionStage.CONFIGURATION
    ) == ("integer_range",)


@pytest.mark.parametrize("field", ("mandatory_boundaries", "prohibited_boundaries"))
@pytest.mark.parametrize("boundary", (3, 4))
def test_boundary_range_is_validated_once_input_count_is_known(field, boundary):
    resolved = policy(**{field: (boundary,)})
    result = bs.check_preliminary([0, 0, 0], resolved)
    assert codes(result, bc.RejectionStage.CONFIGURATION) == ("boundary_bounds",)
    assert resolved.effective == resolved.requested


def test_singleton_has_no_legal_boundary_and_n_minus_one_is_legal():
    assert type(bs.check_preliminary([0], policy())) is bs.ValidatedInput
    assert codes(
        bs.check_preliminary([0], policy(mandatory_boundaries=(1,))),
        bc.RejectionStage.CONFIGURATION,
    ) == ("boundary_bounds",)
    resolved = policy(mandatory_boundaries=(2,))
    original = source([0, 0, 0], resolved)
    assert bs.check_requested_plan(original, resolved, requested((2, 1))) is None


def test_caller_partition_must_cover_exactly_the_validated_input():
    resolved = policy(explicit_partition=(bc.SegmentSpan(0, 2),))
    for samples in ([0, 0], [0, 0, 0, 0]):
        assert codes(
            bs.check_preliminary(samples, resolved), bc.RejectionStage.CONFIGURATION
        ) == ("partition_coverage",)


@pytest.mark.parametrize(
    "checker,argument",
    (
        (bs.check_requested_plan, None),
        (bs.check_requested_plan, {}),
        (bs.check_explicit_plan, None),
        (bs.check_explicit_plan, requested()),
    ),
)
def test_wrong_plan_records_are_plan_rejections(checker, argument):
    assert codes(checker(source([0] * 4), policy(), argument)) == ("record_type",)


def test_raw_configuration_and_unvalidated_source_are_rejected():
    raw = bp.PolicyRequest(0.25, (0.25,))
    for result in (
        bs.check_preliminary([0], raw),
        bs.check_requested_plan([0] * 4, policy(), requested()),
        bs.check_fidelity(source([0]), raw, [0]),
        bs.check_complete_size(raw, observed(100)),
    ):
        assert codes(result, bc.RejectionStage.CONFIGURATION) == ("record_type",)


@pytest.mark.parametrize("codec", ("raw", "varint", "zero-run"))
def test_valid_mixed_predictor_and_q_plan_and_all_global_codecs(codec):
    samples = [0.1, 0.3, 5, 7, 9]
    resolved = policy(quantization_steps=(0.1, 0.25), mandatory_boundaries=(2,))
    original = source(samples, resolved)
    request = requested(
        (2, 3), predictors=("mean", "linear"), steps=(0.1, 0.25), codec=codec
    )
    plan = bi.prepare_explicit_plan(samples, request)
    assert bs.check_requested_plan(original, resolved, request) is None
    assert bs.check_explicit_plan(original, resolved, plan) is None
    assert plan.segments[0].represented_q == 0.10000000149011612
    assert plan.segments[1].represented_q == 0.25


def test_complete_sample_coverage_and_sample_count_are_required_without_repair():
    request = requested((2,))
    resolved = policy()
    assert codes(bs.check_requested_plan(source([0] * 3), resolved, request)) == (
        "sample_count",
    )
    assert request.sample_count == 2 and request.segments[0].span.end_idx == 1
    # Malformed coverage never even enters the specification as a valid record.
    with pytest.raises(bc.ContractError, match="partition_coverage"):
        bc.RequestedPlan(3, request.segments, "raw")
    with pytest.raises(bc.ContractError, match="partition_contiguity"):
        bc.RequestedPlan(
            3,
            (
                bc.RequestedSegment(bc.SegmentSpan(0, 0), "mean", 0.25),
                bc.RequestedSegment(bc.SegmentSpan(2, 2), "mean", 0.25),
            ),
            "raw",
        )


@pytest.mark.parametrize(
    "lengths,changes,expected",
    (
        ((1, 3), {"min_segment_length": 2}, ("constraint.min_segment_length",)),
        ((2, 1), {"min_segment_length": 2}, ("constraint.min_segment_length",)),
        ((2, 3), {"max_segment_length": 2}, ("constraint.max_segment_length",)),
        ((2, 2), {"max_segments": 1}, ("constraint.max_segments",)),
        (
            (2, 2),
            {"min_segment_length": 2, "max_segment_length": 2, "max_segments": 2},
            (),
        ),
    ),
)
def test_actual_segment_length_and_count_limits(lengths, changes, expected):
    resolved = policy(**changes)
    original = source([0] * sum(lengths), resolved)
    result = bs.check_requested_plan(original, resolved, requested(lengths))
    assert (() if result is None else codes(result)) == expected


@pytest.mark.parametrize("enabled", (False, True))
def test_short_final_exception_requires_permission_and_does_not_apply_to_other_segments(
    enabled,
):
    resolved = policy(min_segment_length=2, allow_short_final_segment=enabled)
    original = source([0] * 3, resolved)
    final = bs.check_requested_plan(original, resolved, requested((2, 1)))
    if enabled:
        assert final is None
    else:
        assert codes(final) == ("constraint.min_segment_length",)
    assert codes(bs.check_requested_plan(original, resolved, requested((1, 2)))) == (
        "constraint.min_segment_length",
    )


def test_tail_permission_does_not_override_maximum_count_length_or_boundary():
    resolved = policy(
        min_segment_length=2,
        max_segment_length=2,
        max_segments=1,
        allow_short_final_segment=True,
        mandatory_boundaries=(1,),
    )
    original = source([0] * 4, resolved)
    assert codes(bs.check_requested_plan(original, resolved, requested((1, 3)))) == (
        "constraint.max_segments",
        "constraint.min_segment_length",
        "constraint.max_segment_length",
    )


def test_boundaries_are_segment_start_indices_after_the_first():
    resolved = policy(mandatory_boundaries=(2, 4), prohibited_boundaries=(1, 3, 5))
    original = source([0] * 6, resolved)
    assert bs.check_requested_plan(original, resolved, requested((2, 2, 2))) is None
    result = bs.check_requested_plan(original, resolved, requested((1, 2, 3)))
    assert codes(result) == (
        "constraint.mandatory_boundary",
        "constraint.mandatory_boundary",
        "constraint.prohibited_boundary",
        "constraint.prohibited_boundary",
    )
    assert tuple(v.message for v in result.violations) == (
        "missing required boundary 2",
        "missing required boundary 4",
        "prohibited boundary 1 is present",
        "prohibited boundary 3 is present",
    )


def test_explicit_caller_partition_is_binding_and_cannot_be_resegmented():
    spans = (bc.SegmentSpan(0, 1), bc.SegmentSpan(2, 3))
    resolved = policy(explicit_partition=spans, allow_short_final_segment=True)
    original = source([0] * 4, resolved)
    assert bs.check_requested_plan(original, resolved, requested()) is None
    altered = requested((1, 3))
    assert codes(bs.check_requested_plan(original, resolved, altered)) == (
        "constraint.explicit_partition",
    )
    assert tuple(s.span for s in altered.segments) != spans
    assert resolved.effective.explicit_partition == spans


@pytest.mark.parametrize(
    "segmentation", ("explicit", "auto", "v2-adaptive", "fixed", True, ("v2-fixed",))
)
def test_segmentation_permission_is_explicit(segmentation):
    resolved = policy(segmentation_strategies=("v2-fixed",), fixed_segment_length=2)
    assert codes(
        bs.check_requested_plan(
            source([0] * 4, resolved), resolved, requested(), segmentation=segmentation
        )
    ) == ("segmentation_permission",)


@pytest.mark.parametrize("enabled", (False, True))
def test_fixed_controls_and_short_tail_permission(enabled):
    resolved = policy(fixed_segment_length=2, allow_short_final_segment=enabled)
    original = source([0] * 3, resolved)
    result = bs.check_requested_plan(
        original, resolved, requested((2, 1)), segmentation="v2-fixed"
    )
    if enabled:
        assert result is None
    else:
        assert codes(result) == ("constraint.short_final_segment",)
    assert "fixed_control" in codes(
        bs.check_requested_plan(
            original, resolved, requested((1, 2)), segmentation="v2-fixed"
        )
    )


@pytest.mark.parametrize("enabled", (False, True))
def test_legacy_adaptive_controls_and_short_tail_permission(enabled):
    resolved = policy(
        adaptive_min_length=2, adaptive_max_length=3, allow_short_final_segment=enabled
    )
    original = source([0] * 3, resolved)
    result = bs.check_requested_plan(
        original, resolved, requested((2, 1)), segmentation="v2-adaptive"
    )
    if enabled:
        assert result is None
    else:
        assert codes(result) == ("constraint.adaptive_min_length",)
    assert codes(
        bs.check_requested_plan(
            source([0] * 4, resolved),
            resolved,
            requested((4,)),
            segmentation="v2-adaptive",
        )
    ) == ("constraint.adaptive_max_length",)


def test_adaptive_mse_remains_proposal_criterion_and_cannot_certify_fidelity():
    resolved = policy(
        epsilon=0,
        quantization_steps=(3,),
        adaptive_min_length=2,
        adaptive_max_length=2,
        adaptive_mse_threshold=0,
    )
    samples = [0, 2]
    spans = bi.AdaptiveSegmentation("mean", 2, 2, 0).propose(samples)
    assert spans == (bc.SegmentSpan(0, 1),)  # Legacy retains its failing minimum.
    request = requested((2,), steps=(3,))
    original = source(samples, resolved)
    plan = bi.prepare_explicit_plan(samples, request)
    assert (
        bs.check_explicit_plan(original, resolved, plan, segmentation="v2-adaptive")
        is None
    )
    assert codes(bs.check_fidelity(original, resolved, [1, 1])) == (
        "constraint.max_abs_error",
    )


def test_disallowed_predictor_q_and_global_codec_in_stable_order():
    resolved = policy(
        predictors=("linear",), quantization_steps=(0.5,), codecs=("varint",)
    )
    original = source([0] * 4, resolved)
    result = bs.check_requested_plan(original, resolved, requested())
    assert codes(result) == (
        "codec_permission",
        "predictor_permission",
        "q_permission",
        "predictor_permission",
        "q_permission",
    )


def test_q_permission_is_for_requested_values_not_just_a_binary32_collision():
    resolved = policy(quantization_steps=(1.99999999,))
    original = source([1], resolved)
    assert codes(
        bs.check_requested_plan(original, resolved, requested((1,), steps=(2,)))
    ) == ("q_permission",)
    request = requested((1,), steps=(1.99999999,))
    plan = bc.ExplicitPlan(
        request,
        (
            bc.ResolvedSegment(
                request.segments[0],
                bc.SourcePredictionParameters(0, 0, 0, 0),
                bc.RepresentedPredictorParameters(0, 0, 0, 0),
                2.0,
                (0,),
            ),
        ),
    )
    assert bs.check_explicit_plan(original, resolved, plan) is None
    assert codes(
        bs.check_explicit_plan(
            original,
            resolved,
            replace(plan, segments=(replace(plan.segments[0], residuals=(1,)),)),
        )
    ) == ("residual_correspondence",)


@pytest.mark.parametrize("represented_q", (0.100000001, 0.1, 0.25, 1e-300, 1e100))
def test_effective_q_must_equal_actual_representation_of_requested_value(represented_q):
    resolved = policy(quantization_steps=(0.1,))
    original = source([0, 1], resolved)
    plan = bi.prepare_explicit_plan(original.samples, requested((2,), steps=(0.1,)))
    altered = replace(
        plan, segments=(replace(plan.segments[0], represented_q=represented_q),)
    )
    assert codes(bs.check_explicit_plan(original, resolved, altered)) == (
        "represented_q_mismatch",
    )


@pytest.mark.parametrize("field", ("mean", "slope", "intercept", "seed"))
@pytest.mark.parametrize("predictor", ("mean", "linear"))
def test_all_active_and_inactive_predictor_parameters_must_match_source_rounding(
    field, predictor
):
    original = source([0.1, 0.3])
    plan = bi.prepare_explicit_plan(
        original.samples, requested((2,), predictors=(predictor,))
    )
    represented = replace(plan.segments[0].represented, **{field: 1.00000001})
    altered = replace(
        plan, segments=(replace(plan.segments[0], represented=represented),)
    )
    result = bs.check_explicit_plan(original, policy(), altered)
    assert codes(result) == ("represented_parameter_mismatch",)
    assert result.violations[0].path.endswith(f"represented.{field}")


def test_inactive_source_overflow_is_a_plan_rejection():
    original = source([0])
    plan = bi.prepare_explicit_plan([0], requested((1,)))
    altered = replace(
        plan,
        segments=(
            replace(
                plan.segments[0], source=replace(plan.segments[0].source, slope=1e100)
            ),
        ),
    )
    assert codes(bs.check_explicit_plan(original, policy(), altered)) == (
        "unrepresentable",
    )


def test_non_q_underflow_is_allowed_and_zero_signs_remain_significant():
    request = requested((1,))
    segment = bc.ResolvedSegment(
        request.segments[0],
        bc.SourcePredictionParameters(-1e-300, -0.0, 0, -0.0),
        bc.RepresentedPredictorParameters(-0.0, -0.0, 0, -0.0),
        0.25,
        (0,),
    )
    original = source([0])
    assert (
        bs.check_explicit_plan(original, policy(), bc.ExplicitPlan(request, (segment,)))
        is None
    )
    altered = replace(segment, represented=replace(segment.represented, mean=0.0))
    assert codes(
        bs.check_explicit_plan(original, policy(), bc.ExplicitPlan(request, (altered,)))
    ) == ("represented_parameter_mismatch",)


def test_residual_correspondence_is_checked_for_every_sample_and_local_coordinate():
    samples = [10, 11, 0, 2, 4]
    original = source(samples)
    request = requested((2, 3), predictors=("mean", "linear"), steps=(0.25, 0.5))
    plan = bi.prepare_explicit_plan(samples, request)
    assert bs.check_explicit_plan(original, policy(), plan) is None
    altered = replace(
        plan,
        segments=(
            replace(plan.segments[0], residuals=(2, -2)),
            replace(plan.segments[1], residuals=(0, 1, 2)),
        ),
    )
    result = bs.check_explicit_plan(original, policy(), altered)
    assert codes(result) == ("residual_correspondence",) * 4
    assert tuple(v.path for v in result.violations) == (
        "explicit.segments[0].residuals[0]",
        "explicit.segments[0].residuals[1]",
        "explicit.segments[1].residuals[1]",
        "explicit.segments[1].residuals[2]",
    )


@pytest.mark.parametrize(
    "value,expected",
    ((bc.INT32_MIN, ()), (bc.INT32_MAX, ()), (bc.INT32_MAX + 1, ("integer_range",))),
)
def test_independent_quantized_integer_domain(value, expected):
    resolved = policy(quantization_steps=(1,))
    request = requested((1,), steps=(1,))
    plan = zero_model(request, ((min(value, bc.INT32_MAX),),))
    result = bs.check_explicit_plan(source([value], resolved), resolved, plan)
    assert (() if result is None else codes(result)) == expected


def test_nonfinite_computed_residual_ratio_is_rejected():
    resolved = policy(quantization_steps=(2**-149,))
    request = requested((1,), steps=(2**-149,))
    plan = zero_model(request, ((0,),))
    result = bs.check_explicit_plan(source([1e308], resolved), resolved, plan)
    assert codes(result) == ("nonfinite",)
    assert result.violations[0].path.endswith(".ratio")


@pytest.mark.parametrize(
    "values,expected",
    (
        ((-0.25, 0.25), None),
        ((0, 0), None),
        ((0, math.nextafter(0.25, math.inf)), "constraint.max_abs_error"),
        ((-math.nextafter(0.25, math.inf), 0), "constraint.max_abs_error"),
    ),
)
def test_exact_fidelity_threshold_and_immediately_above(values, expected):
    result = bs.check_fidelity(source([0, 0]), policy(), values)
    assert result is None if expected is None else codes(result) == (expected,)


def test_zero_error_tolerance_and_violation_not_averaged_or_clipped():
    resolved = policy(epsilon=0)
    original = source([0, -0.0, 2, 1], resolved)
    assert bs.check_fidelity(original, resolved, [0, 0, 2, 1]) is None
    assert codes(
        bs.check_fidelity(original, resolved, [0, 0, 2, math.nextafter(1, math.inf)])
    ) == ("constraint.max_abs_error",)
    assert codes(bs.check_fidelity(source([0, 0, 0, 0]), policy(), [0, 0, 0, 0.5])) == (
        "constraint.max_abs_error",
    )


@pytest.mark.parametrize(
    "value", (math.nan, math.inf, -math.inf, True, False, None, "0", 10**400)
)
def test_nonfinite_or_invalid_reconstruction_values(value):
    result = bs.check_fidelity(source([0, 0]), policy(), [0, value])
    codes(result)
    assert result.violations[0].path == "reconstructed[1]"


def test_nonfinite_computed_error_is_rejected_even_with_finite_samples():
    result = bs.check_fidelity(source([-1e308]), policy(epsilon=1e308), [1e308])
    assert codes(result) == ("nonfinite",)
    assert result.violations[0].path == "fidelity.errors[0]"


def test_every_sample_is_validated_even_after_a_finite_threshold_violation():
    result = bs.check_fidelity(source([0, 0]), policy(), [1, math.inf])
    assert codes(result) == ("nonfinite",)


@pytest.mark.parametrize("values", ([], [0], [0, 0, 0]))
def test_reconstructed_count_must_match(values):
    assert codes(bs.check_fidelity(source([0, 0]), policy(), values)) == (
        "reconstruction_count",
    )


@pytest.mark.parametrize("values", (None, "00", {0, 1}, iter((0, 0))))
def test_malformed_reconstruction_container(values):
    assert codes(bs.check_fidelity(source([0, 0]), policy(), values)) == (
        "sample_container",
    )


def test_maximum_error_diagnostic_uses_first_worst_sample_deterministically():
    result = bs.check_fidelity(source([0, 0, 0]), policy(), [1, -1, 0.5])
    assert result.violations == (
        bc.ConstraintViolation(
            "constraint.max_abs_error",
            "reconstructed[0]",
            "max_abs_error 1 exceeds epsilon 0.25",
        ),
    )


@pytest.mark.parametrize(
    "count,expected", ((99, None), (100, None), (101, "constraint.max_artifact_bytes"))
)
def test_complete_observed_size_at_and_above_limit(count, expected):
    result = bs.check_complete_size(policy(max_artifact_bytes=100), observed(count))
    assert result is None if expected is None else codes(result) == (expected,)


@pytest.mark.parametrize("kind", (bc.CostKind.ESTIMATED, bc.CostKind.EXACT_COMPONENT))
@pytest.mark.parametrize("limit", (None, 100))
def test_non_observed_cost_is_not_complete_size_evidence_even_if_under_limit(
    kind, limit
):
    result = bs.check_complete_size(
        policy(max_artifact_bytes=limit), bc.CostEvidence(kind, 1, "artifact")
    )
    assert codes(result) == ("observed_artifact_required",)


@pytest.mark.parametrize("cost", (100, None, {"byte_count": 100}, b"artifact"))
def test_untyped_cost_counts_or_artifact_bytes_are_not_verifier_evidence(cost):
    assert codes(bs.check_complete_size(policy(), cost)) == ("record_type",)


def test_final_constraints_aggregate_fidelity_then_size_without_artifact_certification():
    resolved = policy(max_artifact_bytes=100)
    original = source([0, 0], resolved)
    assert (
        bs.check_final_constraints(original, resolved, [0.25, -0.25], observed(100))
        is None
    )
    assert codes(
        bs.check_final_constraints(original, resolved, [0.5, 0], observed(101))
    ) == (
        "constraint.max_abs_error",
        "constraint.max_artifact_bytes",
    )
    assert bs.check_complete_size(policy(), observed(core.MAX_INPUT_BYTES)) is None


def test_rejection_does_not_mutate_policy_relax_constraints_or_imply_global_infeasibility():
    resolved = policy(
        min_segment_length=2,
        max_segment_length=2,
        max_segments=2,
        mandatory_boundaries=(2,),
    )
    before = bp.resolve_policy(resolved.requested)
    original = source([0] * 4, resolved)
    rejected = requested((1, 3))
    first = bs.check_requested_plan(original, resolved, rejected)
    assert first == bs.check_requested_plan(original, resolved, rejected)
    assert codes(first) == (
        "constraint.min_segment_length",
        "constraint.max_segment_length",
        "constraint.mandatory_boundary",
    )
    assert resolved == before
    assert bs.check_requested_plan(original, resolved, requested((2, 2))) is None
    assert tuple(s.span.sample_count for s in rejected.segments) == (1, 3)
    assert resolved.requested.allow_short_final_segment is False


def test_specification_does_not_resolve_prepare_execute_strategies_or_certify(
    monkeypatch,
):
    resolved = policy()
    original = source([0] * 4, resolved)
    request = requested()
    plan = bi.prepare_explicit_plan(original.samples, request)

    def forbidden(*args, **kwargs):
        pytest.fail(
            "specification executed resolution, transformation or certification"
        )

    monkeypatch.setattr(bp, "resolve_policy", forbidden)
    monkeypatch.setattr(bi, "prepare_explicit_plan", forbidden)
    monkeypatch.setattr(bi, "represent_segment_metadata", forbidden)
    for kind, method in (
        (bi.FixedSegmentation, "propose"),
        (bi.AdaptiveSegmentation, "propose"),
        (bi.MeanPrediction, "fit"),
        (bi.LinearPrediction, "predict"),
        (bi.ExplicitStepQuantization, "quantize"),
        (bi.RawCoding, "encode"),
    ):
        monkeypatch.setattr(kind, method, forbidden)
    for name in (
        "_round_segment_entry_v2",
        "_quantize_residuals_at_step",
        "quantize_residuals",
        "encode_timeseries_v2",
        "decode_timeseries",
    ):
        monkeypatch.setattr(core, name, forbidden)
    monkeypatch.setattr(bc, "VerifiedArtifact", forbidden)
    monkeypatch.setattr(bc, "VerificationEvidence", forbidden)
    assert bs.check_requested_plan(original, resolved, request) is None
    assert bs.check_explicit_plan(original, resolved, plan) is None
    assert (
        bs.check_final_constraints(original, resolved, [0] * 4, observed(100)) is None
    )


@pytest.mark.parametrize("error_type", (RuntimeError, ValueError, TypeError))
def test_unexpected_internal_failure_is_not_reported_as_plan_rejection(
    monkeypatch, error_type
):
    resolved = policy()
    original = source([0, 0], resolved)
    plan = bi.prepare_explicit_plan(original.samples, requested((2,)))

    def broken(*args, **kwargs):
        raise error_type("reference evaluation failed")

    monkeypatch.setattr(bs, "_binary32", broken)
    assert bs.check_explicit_plan(original, resolved, plan) == bc.EvaluationFailure(
        "check_explicit_plan",
        "internal_evaluation_failure",
        f"unexpected {error_type.__name__} during constraint evaluation: reference evaluation failed",
    )


def test_final_constraints_propagate_internal_failure_without_artifact_acceptance(
    monkeypatch,
):
    resolved = policy()
    original = source([0], resolved)
    failure = bc.EvaluationFailure("verifier", "internal_failure", "check failed")
    monkeypatch.setattr(bs, "check_fidelity", lambda *args: failure)
    assert bs.check_final_constraints(original, resolved, [0], observed(100)) is failure


def test_positive_binary32_subnormal_q_is_valid_in_an_independently_checked_plan():
    resolved = policy(quantization_steps=(2**-149,))
    request = requested((1,), steps=(2**-149,))
    plan = zero_model(request, ((0,),))
    assert bs.check_explicit_plan(source([0], resolved), resolved, plan) is None


@pytest.mark.parametrize(
    "original,observed,epsilon",
    (
        (2**53 + 1, float(2**53), 0),
        (2**53 + 1, float(2**53), 1),
        (2**53 + 1, float(2**53), 2),
        (-(2**-149), 0.5, 0.5),
        (-(2**-149), 0.5, math.nextafter(0.5, math.inf)),
        (-0.0, 0, 0),
        (0, -0.0, 0),
        (-(2**-1074), 0.0, 0),
        (-(2**-1074), 0.0, 2**-1074),
        (2**53 + 1, -(2**-1074), 2**53 + 1),
        (2**53 + 1, 2**-1074, 2**53 + 1),
        (
            float.fromhex("0x1.fffffffffffffp+1023"),
            0,
            float.fromhex("0x1.fffffffffffffp+1023"),
        ),
    ),
)
def test_g01_specification_against_independent_integer_ratio_oracle(
    original, observed, epsilon
):
    a, b = original.as_integer_ratio()
    c, d = observed.as_integer_ratio()
    p, q = epsilon.as_integer_ratio()
    eligible = abs(a * d - c * b) * q <= p * b * d
    resolved = policy(epsilon=epsilon)
    validated = source([original], resolved)
    assert validated.samples[0] is original
    result = bs.check_fidelity(validated, resolved, [observed])
    if eligible:
        assert result is None, result
    else:
        assert codes(result) == ("constraint.max_abs_error",)


def test_g01_diagnostic_upper_bound_exact_rounding_subnormals_and_overflow():
    from fractions import Fraction
    import sys

    errors = (
        Fraction(0),
        Fraction(1, 2),
        Fraction(1, 2) + Fraction(1, 2**149),
        Fraction(1, 2**1074),
        Fraction(1, 2**1075),
        Fraction(2**53 + 1),
        Fraction(sys.float_info.max),
        Fraction(sys.float_info.max) + 1,
        Fraction(sys.float_info.max) * 2,
    )
    for exact in errors:
        measured = bs._error_upper_bound(exact)
        assert type(measured) is float
        if math.isinf(measured):
            assert exact > Fraction(sys.float_info.max)
        else:
            # Cross products, without using the implementation conversion.
            numerator, denominator = measured.as_integer_ratio()
            assert numerator * exact.denominator >= exact.numerator * denominator
            if measured:
                numerator, denominator = math.nextafter(measured, 0).as_integer_ratio()
                assert numerator * exact.denominator < exact.numerator * denominator
