"""Deterministic contract tests, without adapters or numerical codec execution."""

from dataclasses import FrozenInstanceError, fields, is_dataclass, replace
from enum import Enum

import pytest

from lasagna2 import _balance_contracts as bc
from lasagna2 import core


def requested_segment(start=0, end=1, predictor="mean", q=0.25):
    return bc.RequestedSegment(bc.SegmentSpan(start, end), predictor, q)


def requested_plan(codec="raw"):
    return bc.RequestedPlan(
        3,
        (requested_segment(), requested_segment(2, 2, "linear", 0.5)),
        codec,
    )


def resolved_segment(request=None):
    request = requested_segment() if request is None else request
    return bc.ResolvedSegment(
        request,
        bc.SourcePredictionParameters(1.00000001, 0.100000001, 2.00000001, 3.00000001),
        bc.RepresentedPredictorParameters(1.0, 0.1, 2.0, 3.0),
        0.25000001,
        (0,) * request.span.sample_count,
    )


def explicit_plan(codec="raw"):
    request = requested_plan(codec)
    return bc.ExplicitPlan(
        request, tuple(resolved_segment(segment) for segment in request.segments)
    )


def verified_artifact():
    # This fixture represents a trusted verifier's attestation, not a real encode.
    return bc.VerifiedArtifact(
        explicit_plan(),
        b"fixture",
        bc.CostEvidence(bc.CostKind.OBSERVED_ARTIFACT, 7, "artifact"),
        bc.VerificationEvidence("test-verifier", 3, tuple(bc.VerificationCheck)),
    )


@pytest.mark.parametrize("codec", ("raw", "varint", "zero-run"))
def test_valid_requested_and_explicit_plans(codec):
    request = requested_plan(codec)
    plan = explicit_plan(codec)
    assert plan.requested == request
    assert plan.codec == codec
    assert plan.sample_count == 3
    assert tuple(s.span.sample_count for s in request.segments) == (2, 1)
    assert plan.segments[1].requested.predictor == "linear"


def test_source_and_represented_parameters_and_steps_remain_separate():
    segment = resolved_segment()
    assert type(segment.source) is bc.SourcePredictionParameters
    assert type(segment.represented) is bc.RepresentedPredictorParameters
    for field in ("mean", "slope", "intercept", "seed"):
        assert getattr(segment.source, field) != getattr(segment.represented, field)
    assert segment.requested.requested_q == 0.25
    assert segment.represented_q == 0.25000001
    # Structural validity does not certify binary32, rounding or correspondence.
    unrelated = bc.RepresentedPredictorParameters(9e100, -4.25, 16, -0.0)
    assert replace(segment, represented=unrelated).represented is unrelated
    with pytest.raises(bc.ContractError, match="record_type"):
        replace(segment, represented=segment.source)
    with pytest.raises(bc.ContractError, match="record_type"):
        replace(segment, source=segment.represented)


def assert_deeply_immutable(value):
    if is_dataclass(value):
        assert value.__dataclass_params__.frozen
        assert not hasattr(value, "__dict__")
        for field in fields(value):
            child = getattr(value, field.name)
            with pytest.raises((FrozenInstanceError, AttributeError)):
                setattr(value, field.name, child)
            assert_deeply_immutable(child)
    elif type(value) is tuple:
        for child in value:
            assert_deeply_immutable(child)
    else:
        assert type(value) in (str, bytes, int, float) or isinstance(value, Enum)
    hash(value)


def test_records_are_deeply_immutable_and_safe_to_share():
    request = requested_plan()
    first = explicit_plan()
    second = bc.ExplicitPlan(first.requested, first.segments)
    declaration = bc.StrategyDeclaration(
        "fixture", ("fixed",), (), bc.StateScope.NONE, bc.StateScope.NONE
    )
    violation = bc.ConstraintViolation("coverage", "plan.segments", "cover all samples")
    records = (
        request,
        first,
        second,
        declaration,
        bc.EncodedResidualPayload(2, b"fixture"),
        verified_artifact(),
        bc.RejectedPlan(bc.RejectionStage.PLAN, (violation,)),
        bc.EvaluationFailure("coding", "unexpected_failure", "codec failed"),
    )
    for record in records:
        assert_deeply_immutable(record)
    assert first.segments is second.segments
    with pytest.raises(TypeError):
        first.segments[0].residuals[0] = 9
    assert second.segments[0].residuals == (0, 0)


@pytest.mark.parametrize(
    "factory",
    (
        lambda: bc.RequestedPlan(2, [requested_segment()], "raw"),
        lambda: bc.RequestedPlan(2, ([requested_segment()],), "raw"),
        lambda: bc.ExplicitPlan(requested_plan(), list(explicit_plan().segments)),
        lambda: replace(resolved_segment(), residuals=[0, 0]),
        lambda: bc.EncodedResidualPayload(1, bytearray(b"x")),
        lambda: bc.EncodedResidualPayload(1, memoryview(b"x")),
        lambda: bc.StrategyDeclaration(
            "s", ["fixed"], (), bc.StateScope.NONE, bc.StateScope.NONE
        ),
        lambda: bc.StrategyDeclaration(
            "s", ("fixed",), ["samples"], bc.StateScope.NONE, bc.StateScope.NONE
        ),
        lambda: bc.StrategyDeclaration(
            "s", (["fixed"],), (), bc.StateScope.NONE, bc.StateScope.NONE
        ),
        lambda: bc.VerificationEvidence("v", 1, list(bc.VerificationCheck)),
        lambda: replace(verified_artifact(), artifact=bytearray(b"fixture")),
        lambda: bc.RejectedPlan(bc.RejectionStage.PLAN, []),
        lambda: bc.ConstraintViolation("code", "path", ["mutable"]),
        lambda: bc.EvaluationFailure("stage", "code", {"mutable": True}),
    ),
)
def test_mutable_inputs_and_nested_mutable_state_are_rejected(factory):
    with pytest.raises(ValueError):
        factory()


def test_mutable_subclasses_cannot_enter_immutable_records():
    class MutableInt(int):
        pass

    class MutableSpan(bc.SegmentSpan):
        pass

    class MutableBytes(bytes):
        pass

    for factory in (
        lambda: requested_segment(q=MutableInt(1)),
        lambda: bc.RequestedSegment(MutableSpan(0, 1), "mean", 1.0),
        lambda: bc.EncodedResidualPayload(1, MutableBytes(b"x")),
    ):
        with pytest.raises(bc.ContractError):
            factory()


@pytest.mark.parametrize(
    "count", (0, -1, True, False, 2.0, "2", None, core.MAX_POINTS + 1)
)
def test_invalid_sample_counts(count):
    with pytest.raises(bc.ContractError):
        bc.RequestedPlan(count, (requested_segment(),), "raw")


def test_empty_requested_and_explicit_partitions():
    with pytest.raises(bc.ContractError, match="plan.segments.count"):
        bc.RequestedPlan(1, (), "raw")
    with pytest.raises(bc.ContractError, match="segment_count"):
        bc.ExplicitPlan(requested_plan(), ())


@pytest.mark.parametrize(
    "count,spans,code",
    (
        (4, ((0, 0), (2, 3)), "partition_contiguity"),  # gap
        (3, ((0, 1), (1, 2)), "partition_contiguity"),  # overlap
        (3, ((2, 2), (0, 1)), "partition_contiguity"),  # reversed order
        (2, ((0, 0), (0, 1)), "partition_contiguity"),  # repeated start
        (3, ((1, 2),), "partition_contiguity"),  # missing prefix
        (3, ((0, 1),), "partition_coverage"),  # missing suffix
        (2, ((0, 2),), "segment_bounds"),  # endpoint outside plan
    ),
)
def test_partition_invariants(count, spans, code):
    segments = tuple(requested_segment(start, end) for start, end in spans)
    with pytest.raises(bc.ContractError) as caught:
        bc.RequestedPlan(count, segments, "raw")
    assert caught.value.violations[0].code == code


@pytest.mark.parametrize(
    "start,end",
    (
        (-1, 0),
        (2, 1),
        (0, -1),
        (True, 1),
        (0, False),
        (0.0, 1),
        (0, 1.0),
        (0, core.MAX_POINTS),
        (core.MAX_POINTS, core.MAX_POINTS),
    ),
)
def test_invalid_endpoints(start, end):
    with pytest.raises(bc.ContractError):
        bc.SegmentSpan(start, end)


@pytest.mark.parametrize("residuals", ((), (0,), (0, 0, 0)))
def test_incorrect_residual_counts(residuals):
    with pytest.raises(bc.ContractError, match="residual_count"):
        replace(resolved_segment(), residuals=residuals)


@pytest.mark.parametrize(
    "parameter_type",
    (bc.SourcePredictionParameters, bc.RepresentedPredictorParameters),
)
@pytest.mark.parametrize("field", ("mean", "slope", "intercept", "seed"))
@pytest.mark.parametrize(
    "value",
    (float("nan"), float("inf"), -float("inf"), True, False, "1", None, 10**400),
)
def test_invalid_prediction_fields(parameter_type, field, value):
    values = dict(mean=0.0, slope=0.0, intercept=0.0, seed=0.0)
    values[field] = value
    with pytest.raises(bc.ContractError):
        parameter_type(**values)


@pytest.mark.parametrize(
    "q",
    (
        0,
        -0.0,
        -1,
        float("nan"),
        float("inf"),
        -float("inf"),
        True,
        False,
        "0.25",
        None,
        10**400,
    ),
)
def test_invalid_requested_and_represented_q(q):
    with pytest.raises(bc.ContractError):
        requested_segment(q=q)
    with pytest.raises(bc.ContractError):
        replace(resolved_segment(), represented_q=q)


def test_positive_finite_q_is_preserved_without_wire_conversion():
    for q in (1, 2**-149, 1e-300, 1e300):
        assert requested_segment(q=q).requested_q == q
        assert replace(resolved_segment(), represented_q=q).represented_q == q


@pytest.mark.parametrize(
    "value",
    (True, False, 1.0, 1.5, "1", None, core.INT32_MIN - 1, core.INT32_MAX + 1),
)
def test_residuals_must_be_actual_signed_int32(value):
    with pytest.raises(bc.ContractError):
        replace(resolved_segment(), residuals=(value, 0))


def test_signed_int32_endpoints_are_valid_without_conversion():
    values = (core.INT32_MIN, core.INT32_MAX)
    result = replace(resolved_segment(), residuals=values)
    assert result.residuals is values
    assert all(type(value) is int for value in result.residuals)


@pytest.mark.parametrize(
    "predictor",
    ("rw", "random-walk", "auto", "MEAN", "", 0, 1, True, None, ["mean"]),
)
def test_unsupported_predictors(predictor):
    with pytest.raises(bc.ContractError, match="unsupported_identifier"):
        requested_segment(predictor=predictor)


@pytest.mark.parametrize(
    "codec",
    ("auto", "zero_run", "RAW", "", 0, 1, 2, True, None, ("raw", "varint")),
)
def test_unsupported_codecs(codec):
    with pytest.raises(bc.ContractError, match="unsupported_identifier"):
        requested_plan(codec)


def test_codec_has_global_stream_scope_only():
    plan = explicit_plan("zero-run")
    assert plan.codec == plan.requested.codec
    for record_type in (
        bc.RequestedSegment,
        bc.ResolvedSegment,
        bc.EncodedResidualPayload,
    ):
        assert "codec" not in {field.name for field in fields(record_type)}
    with pytest.raises(TypeError):
        bc.EncodedResidualPayload(1, b"x", codec="raw")
    with pytest.raises(TypeError):
        bc.RequestedSegment(bc.SegmentSpan(0, 0), "mean", 1.0, codec="raw")


@pytest.mark.parametrize(
    "different_request",
    (
        requested_segment(0, 0),
        requested_segment(predictor="linear"),
        requested_segment(q=0.5),
    ),
)
def test_explicit_segments_must_preserve_requested_choices(different_request):
    plan = explicit_plan()
    altered = resolved_segment(different_request)
    with pytest.raises(bc.ContractError, match="request_mismatch"):
        replace(plan, segments=(altered, plan.segments[1]))
    with pytest.raises(bc.ContractError, match="segment_count"):
        replace(plan, segments=(plan.segments[0],))


def test_existing_structural_limits_without_large_allocations(monkeypatch):
    result = verified_artifact()
    # Constants come from V2, not a second set of independently chosen ceilings.
    for name in (
        "MAX_POINTS",
        "MAX_SEGMENTS",
        "MAX_SEGMENT_POINTS",
        "MAX_RESIDUAL_BLOCK_BYTES",
        "MAX_INPUT_BYTES",
    ):
        assert getattr(bc, name) == getattr(core, name)
    assert bc.SegmentSpan(0, core.MAX_POINTS - 1).sample_count == core.MAX_POINTS
    monkeypatch.setattr(bc, "MAX_SEGMENTS", 1)
    with pytest.raises(bc.ContractError, match="plan.segments.count"):
        requested_plan()
    monkeypatch.setattr(bc, "MAX_SEGMENT_POINTS", 1)
    with pytest.raises(bc.ContractError, match="span.sample_count"):
        bc.SegmentSpan(0, 1)
    with pytest.raises(bc.ContractError, match="payload.residual_count"):
        bc.EncodedResidualPayload(2, b"x")
    monkeypatch.setattr(bc, "MAX_RESIDUAL_BLOCK_BYTES", 1)
    with pytest.raises(bc.ContractError, match="byte_limit"):
        bc.EncodedResidualPayload(1, b"xx")
    monkeypatch.setattr(bc, "MAX_INPUT_BYTES", 1)
    with pytest.raises(bc.ContractError, match="byte_limit"):
        replace(result, artifact=b"xx")


@pytest.mark.parametrize(
    "count", (True, False, 0, -1, 1.0, core.MAX_SEGMENT_POINTS + 1)
)
def test_payload_count_validation(count):
    with pytest.raises(bc.ContractError):
        bc.EncodedResidualPayload(count, b"x")


def test_positive_residual_count_requires_nonempty_payload():
    with pytest.raises(bc.ContractError, match="empty_payload"):
        bc.EncodedResidualPayload(1, b"")


def test_deterministic_structured_rejection_information():
    results = []
    diagnostics = []
    for _ in range(2):
        with pytest.raises(bc.ContractError) as caught:
            bc.RequestedPlan(3, (requested_segment(1, 2),), "raw")
        results.append(bc.RejectedPlan(bc.RejectionStage.PLAN, caught.value.violations))
        diagnostics.append(str(caught.value))
    assert results[0] == results[1]
    assert diagnostics[0] == diagnostics[1]
    assert results[0].violations == (
        bc.ConstraintViolation(
            "partition_contiguity", "plan.segments[0]", "expected start_idx 0"
        ),
    )
    config = bc.RejectedPlan(bc.RejectionStage.CONFIGURATION, results[0].violations)
    assert config.stage is bc.RejectionStage.CONFIGURATION
    failure = bc.EvaluationFailure(
        "coding", "unexpected_exception", "evaluation could not complete"
    )
    assert not isinstance(failure, (bc.RejectedPlan, bc.VerifiedArtifact))
    with pytest.raises(bc.ContractError, match="missing_violations"):
        bc.RejectedPlan(bc.RejectionStage.PLAN, ())


@pytest.mark.parametrize("kind", tuple(bc.CostKind))
def test_cost_evidence_classification_and_success_gate(kind):
    result = verified_artifact()
    evidence = bc.CostEvidence(kind, len(result.artifact), "artifact")
    if kind is bc.CostKind.OBSERVED_ARTIFACT:
        assert replace(result, cost=evidence) == result
    else:
        with pytest.raises(bc.ContractError, match="observed_cost_required"):
            replace(result, cost=evidence)
    exact = bc.CostEvidence(bc.CostKind.EXACT_COMPONENT, 0, "segment[0].payload")
    assert exact.kind is not bc.CostKind.OBSERVED_ARTIFACT


@pytest.mark.parametrize("missing", tuple(bc.VerificationCheck))
def test_partial_verification_cannot_be_accepted(missing):
    result = verified_artifact()
    partial = replace(
        result.verification,
        checks=tuple(check for check in bc.VerificationCheck if check is not missing),
    )
    with pytest.raises(bc.ContractError, match="verification_required"):
        replace(result, verification=partial)


def test_unverified_artifact_and_inconsistent_evidence_cannot_be_accepted():
    result = verified_artifact()
    for evidence in (None, explicit_plan()):
        with pytest.raises(bc.ContractError, match="record_type"):
            replace(result, verification=evidence)
    with pytest.raises(bc.ContractError, match="verification_required"):
        replace(result, verification=replace(result.verification, checks=()))
    with pytest.raises(bc.ContractError, match="observed_cost_required"):
        replace(result, cost=replace(result.cost, byte_count=6))
    with pytest.raises(bc.ContractError, match="decoded_count"):
        replace(
            result, verification=replace(result.verification, decoded_sample_count=2)
        )
    with pytest.raises(bc.ContractError, match="empty_artifact"):
        replace(result, artifact=b"")
    with pytest.raises(bc.ContractError, match="duplicate_check"):
        replace(result.verification, checks=(bc.VerificationCheck.ROUND_TRIP,) * 2)


@pytest.mark.parametrize("value", (True, False, -1, 1.0))
def test_cost_count_rejects_bool_and_noninteger_values(value):
    with pytest.raises(bc.ContractError):
        bc.CostEvidence(bc.CostKind.ESTIMATED, value, "artifact")
    with pytest.raises(bc.ContractError):
        bc.VerificationEvidence("v", value, ())


def test_enum_and_observed_scope_validation():
    with pytest.raises(bc.ContractError, match="cost_scope"):
        bc.CostEvidence(bc.CostKind.OBSERVED_ARTIFACT, 1, "payload")
    with pytest.raises(bc.ContractError, match="record_type"):
        bc.CostEvidence("estimated", 1, "artifact")
    with pytest.raises(bc.ContractError, match="record_type"):
        bc.VerificationEvidence("v", 1, ("serialized_and_decoded",))
    with pytest.raises(bc.ContractError, match="record_type"):
        bc.RejectedPlan("plan", (bc.ConstraintViolation("c", "p", "m"),))


def test_strategy_state_and_reset_declarations():
    declaration = bc.StrategyDeclaration(
        "block-codec",
        ("reversible-int32", "segment-reset"),
        ("block-state",),
        bc.StateScope.BLOCK,
        bc.StateScope.SEGMENT,
    )
    assert declaration.state_dependencies == ("block-state",)
    assert declaration.reset_scope is bc.StateScope.SEGMENT
    with pytest.raises(bc.ContractError, match="reset_scope"):
        replace(declaration, reset_scope=bc.StateScope.NONE)
    with pytest.raises(bc.ContractError, match="reset_scope"):
        replace(declaration, state_scope=bc.StateScope.NONE)
    with pytest.raises(bc.ContractError, match="missing_capabilities"):
        replace(declaration, capabilities=())
    with pytest.raises(bc.ContractError, match="missing_state_dependencies"):
        replace(declaration, state_dependencies=())
    with pytest.raises(bc.ContractError, match="record_type"):
        replace(declaration, reset_scope="segment")


def test_structural_strategy_substitutability_without_concrete_dependencies():
    # Canned fixture responses exercise interfaces, not replacement algorithms.
    declaration = bc.StrategyDeclaration(
        "fixture", ("fixture-capability",), (), bc.StateScope.NONE, bc.StateScope.NONE
    )
    span = bc.SegmentSpan(0, 1)
    source = bc.SourcePredictionParameters(4, 0, 4, 4)
    represented = bc.RepresentedPredictorParameters(4, 0, 4, 4)
    payload = bc.EncodedResidualPayload(2, b"fixture")

    class Segmenter:
        def reset(self):
            pass

        def propose(self, samples):
            assert samples == [4.0, 4.0]
            return (span,)

    class OtherSegmenter:
        reset = Segmenter.reset
        propose = Segmenter.propose

    class Predictor:
        predictor = "mean"

        def reset(self):
            pass

        def fit(self, samples):
            assert samples == [4.0, 4.0]
            return source

        def predict(self, parameters, sample_count):
            assert parameters is represented
            assert sample_count == 2
            return (4.0, 4.0)

    class Quantizer:
        def reset(self):
            pass

        def quantize(self, residuals, *, step):
            assert residuals == (0.0, 0.0) and step == 0.25
            return (0, 0)

        def reconstruct(self, residuals, *, step):
            assert residuals == (0, 0) and step == 0.25
            return (0.0, 0.0)

    class OtherPredictor:
        predictor = "linear"
        reset = Predictor.reset
        fit = Predictor.fit
        predict = Predictor.predict

    class OtherQuantizer:
        reset = Quantizer.reset
        quantize = Quantizer.quantize
        reconstruct = Quantizer.reconstruct

    class Coder:
        codec = "raw"

        def reset(self):
            pass

        def encode(self, residuals):
            assert residuals == (0, 0)
            return payload

        def decode(self, encoded):
            assert encoded is payload
            return (0, 0)

    class OtherCoder:
        codec = "varint"
        reset = Coder.reset
        encode = Coder.encode
        decode = Coder.decode

    for implementation, protocol in (
        (Segmenter, bc.SegmentationStrategy),
        (OtherSegmenter, bc.SegmentationStrategy),
        (Predictor, bc.PredictionStrategy),
        (OtherPredictor, bc.PredictionStrategy),
        (Quantizer, bc.QuantizationStrategy),
        (OtherQuantizer, bc.QuantizationStrategy),
        (Coder, bc.CodingStrategy),
        (OtherCoder, bc.CodingStrategy),
    ):
        implementation.declaration = declaration
        instance = implementation()
        assert isinstance(instance, protocol)
        assert protocol not in implementation.__mro__
        instance.reset()
    for segmenter in (Segmenter(), OtherSegmenter()):
        assert segmenter.propose([4.0, 4.0]) == (span,)
    for predictor in (Predictor(), OtherPredictor()):
        assert predictor.fit([4.0, 4.0]) is source
        assert predictor.predict(represented, 2) == (4.0, 4.0)
    for quantizer in (Quantizer(), OtherQuantizer()):
        assert quantizer.quantize((0.0, 0.0), step=0.25) == (0, 0)
        assert quantizer.reconstruct((0, 0), step=0.25) == (0.0, 0.0)
    for coder in (Coder(), OtherCoder()):
        assert coder.decode(coder.encode((0, 0))) == (0, 0)
    assert not isinstance(object(), bc.SegmentationStrategy)
    assert not isinstance(Segmenter(), bc.PredictionStrategy)


@pytest.mark.parametrize("field", ("code", "path", "message"))
@pytest.mark.parametrize("value", ("", None, True, 1, [], {}))
def test_malformed_violation_uses_consistent_structured_diagnostic(field, value):
    arguments = {"code": "code", "path": "path", "message": "message"}
    arguments[field] = value
    with pytest.raises(bc.ContractError) as caught:
        bc.ConstraintViolation(**arguments)
    assert caught.value.violations == (
        bc.ConstraintViolation(
            "text_type", f"violation.{field}", "expected a nonempty built-in str"
        ),
    )


def test_enum_attributes_are_outside_the_deep_plan_immutability_claim(monkeypatch):
    # Reproduce F1 without leaving mutable state on shared Enum singletons.
    monkeypatch.setattr(bc.StateScope.NONE, "audit_note", [], raising=False)
    bc.StateScope.NONE.audit_note.append("mutable")
    assert bc.StateScope.NONE.audit_note == ["mutable"]
    # Plans contain validated built-in scalars/tuples/records, never these enums.
    assert_deeply_immutable(requested_plan())
    assert_deeply_immutable(explicit_plan())


@pytest.mark.parametrize("field", ("strategy_id", "capabilities", "state_dependencies"))
@pytest.mark.parametrize("text", ("", None, True, 1, []))
def test_invalid_strategy_declaration_text_is_rejected(field, text):
    values = {
        "strategy_id": "fixture",
        "capabilities": ("cap",),
        "state_dependencies": ("state",),
        "state_scope": bc.StateScope.BLOCK,
        "reset_scope": bc.StateScope.SEGMENT,
    }
    values[field] = text if field == "strategy_id" else (text,)
    with pytest.raises(bc.ContractError, match="text_type"):
        bc.StrategyDeclaration(**values)


def test_exact_structural_boundaries_without_large_allocations(monkeypatch):
    monkeypatch.setattr(bc, "MAX_POINTS", 3)
    monkeypatch.setattr(bc, "MAX_SEGMENT_POINTS", 3)
    monkeypatch.setattr(bc, "MAX_SEGMENTS", 3)
    plan = bc.RequestedPlan(3, tuple(requested_segment(i, i) for i in range(3)), "raw")
    assert len(plan.segments) == 3
    assert bc.SegmentSpan(0, 2).sample_count == 3
    with pytest.raises(bc.ContractError):
        bc.SegmentSpan(0, 3)
    with pytest.raises(bc.ContractError, match="partition_contiguity"):
        replace(plan, segments=plan.segments[::-1])
    monkeypatch.setattr(bc, "MAX_RESIDUAL_BLOCK_BYTES", 3)
    assert bc.EncodedResidualPayload(1, b"123").data == b"123"
    with pytest.raises(bc.ContractError, match="byte_limit"):
        bc.EncodedResidualPayload(1, b"1234")


@pytest.mark.parametrize("kind,field", ((str, "predictor"), (float, "requested_q")))
def test_mutable_scalar_subclasses_do_not_enter_requested_plan(kind, field):
    class Mutable(kind):
        pass

    value = Mutable("mean" if kind is str else 0.25)
    value.notes = []
    with pytest.raises(bc.ContractError):
        replace(requested_segment(), **{field: value})


def test_mutable_nested_record_subclasses_do_not_enter_explicit_plan():
    class MutableParameters(bc.RepresentedPredictorParameters):
        pass

    class MutableResolved(bc.ResolvedSegment):
        pass

    segment = resolved_segment()
    with pytest.raises(bc.ContractError, match="record_type"):
        replace(segment, represented=MutableParameters(0, 0, 0, 0))
    subclass = MutableResolved(
        segment.requested,
        segment.source,
        segment.represented,
        segment.represented_q,
        segment.residuals,
    )
    with pytest.raises(bc.ContractError, match="record_type"):
        bc.ExplicitPlan(requested_plan(), (subclass, explicit_plan().segments[1]))
