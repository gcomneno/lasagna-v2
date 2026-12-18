"""M002-F integration gates; no optimizer or competitive experiment."""

import copy
import json
import math
import subprocess
import sys
from dataclasses import FrozenInstanceError, fields, is_dataclass, replace
from pathlib import Path

import pytest

from lasagna2 import _balance_accounting as ba
from lasagna2 import _balance_contracts as bc
from lasagna2 import _balance_ingredients as bi
from lasagna2 import _balance_policy as bp
from lasagna2 import _balance_specification as bs
from lasagna2 import _balance_v2 as bv
from lasagna2 import _balance_verification as v
from lasagna2 import core

CODECS = ("raw", "varint", "zero-run")
CONTEXT = v.ExpectedContext(0.125, "inizio Ω", "µm/秒")


def policy(**changes):
    result = bp.resolve_policy(bp.PolicyRequest(0.5, (0.25, 0.5), **changes))
    assert type(result) is bp.ResolvedPolicy
    return result


def request(codec="raw", mixed=True):
    return bc.RequestedPlan(
        6,
        (
            bc.RequestedSegment(bc.SegmentSpan(0, 1), "mean", 0.25),
            bc.RequestedSegment(
                bc.SegmentSpan(2, 4), "linear" if mixed else "mean", 0.5
            ),
            bc.RequestedSegment(bc.SegmentSpan(5, 5), "mean", 0.25),
        ),
        codec,
    )


def evaluate(samples=None, p=None, plan=None, **kwargs):
    return v.evaluate_explicit_plan(
        [0.1, 2.3, -1.7, 4.9, 1.0, 8.0] if samples is None else samples,
        policy() if p is None else p,
        request() if plan is None else plan,
        dt=CONTEXT.dt,
        t0=CONTEXT.t0,
        unit=CONTEXT.unit,
        **kwargs,
    )


def verify(artifact, samples=None, p=None, context=CONTEXT):
    return v.verify_artifact(
        artifact,
        [0.1, 2.3, -1.7, 4.9, 1.0, 8.0] if samples is None else samples,
        context,
        policy() if p is None else p,
    )


def rejection(result, code=None, stage=bc.RejectionStage.PLAN):
    assert type(result) is bc.RejectedPlan, result
    assert result.stage is stage
    if code:
        assert code in {i.code for i in result.violations}, result


def failure(result, stage):
    assert type(result) is bc.EvaluationFailure, result
    assert result.stage == stage
    assert result.code == "internal_evaluation_failure"


@pytest.mark.parametrize("codec", CODECS)
@pytest.mark.parametrize("mixed", (False, True))
def test_accepted_evaluation_and_independent_verification(codec, mixed):
    samples = [0.1, 2.3, -1.7, 4.9, 1.0, 8.0]
    plan, p = request(codec, mixed), policy()
    snapshot = copy.deepcopy((samples, plan, p))
    accepted = evaluate(samples, p, plan)
    assert type(accepted) is v.AcceptedArtifact
    assert accepted == evaluate(samples, p, plan)
    assert accepted.artifact == evaluate(samples, p, plan).artifact
    assert (samples, plan, p) == snapshot
    checked = verify(accepted.artifact, samples, p)
    assert type(checked) is v.ArtifactVerification
    assert checked.wire.context == CONTEXT
    assert checked.wire.codec == codec
    assert checked.reconstructed == tuple(
        core.decode_timeseries(accepted.artifact).values
    )
    assert checked.max_abs_error <= p.effective.epsilon
    assert checked.evidence == accepted.verification
    assert checked.encoder_only == v.ENCODER_ONLY
    assert (
        accepted.cost.byte_count
        == len(accepted.artifact)
        == checked.wire.ledger.total_bytes
    )
    assert sum(i.byte_count for i in checked.wire.ledger.intervals) == len(
        accepted.artifact
    )
    assert (
        checked.wire.ledger.structural_bytes + checked.wire.ledger.payload_bytes
        == len(accepted.artifact)
    )


@pytest.mark.parametrize("codec", CODECS)
@pytest.mark.parametrize("predictor", ("mean", "linear"))
def test_singleton_zero_error_and_decoder_autonomy_in_separate_process(
    tmp_path, codec, predictor
):
    plan = bc.RequestedPlan(
        1, (bc.RequestedSegment(bc.SegmentSpan(0, 0), predictor, 0.25),), codec
    )
    p = bp.ResolvedPolicy(bp.PolicyRequest(0, (0.25,)))
    result = evaluate([8.0], p, plan)
    assert type(result) is v.AcceptedArtifact
    # The only data input is stdin artifact bytes. The fixed path supplies the
    # existing decoder implementation, never samples/metadata/plan/encoder state.
    root = str(Path(core.__file__).resolve().parents[1])
    program = (
        "import sys,json; sys.path.insert(0," + repr(root) + "); "
        "from lasagna2.core import decode_timeseries; "
        "s=decode_timeseries(sys.stdin.buffer.read()); "
        "assert not any(k.startswith('lasagna2._balance') for k in sys.modules); "
        "print(json.dumps([s.values,s.dt,s.t0,s.unit]))"
    )
    child = subprocess.run(
        [sys.executable, "-I", "-c", program],
        input=result.artifact,
        cwd=tmp_path,
        capture_output=True,
        check=True,
        timeout=30,
    )
    assert json.loads(child.stdout) == [[8.0], CONTEXT.dt, CONTEXT.t0, CONTEXT.unit]


def test_independent_verifier_never_uses_encoder_or_plan(monkeypatch):
    artifact = evaluate().artifact

    def forbidden(*args, **kwargs):
        pytest.fail("verification used encoder state/preparation")

    for module, names in (
        (
            bi,
            (
                "prepare_explicit_plan",
                "prepare_residual_payloads",
                "represent_segment_metadata",
            ),
        ),
        (bv, ("assemble_v2", "validate_components")),
        (bs, ("check_requested_plan", "check_explicit_plan")),
        (core, ("compute_stats", "encode_timeseries_v2", "_round_segment_entry_v2")),
    ):
        for name in names:
            monkeypatch.setattr(module, name, forbidden)
    assert type(verify(artifact)) is v.ArtifactVerification


@pytest.mark.parametrize("codec", CODECS)
def test_fidelity_at_epsilon_immediately_above_and_zero(codec):
    # Mean=0, Q=1, ties-to-even yields zeros and exact max error 0.5.
    plan = bc.RequestedPlan(
        2, (bc.RequestedSegment(bc.SegmentSpan(0, 1), "mean", 1),), codec
    )
    p = bp.ResolvedPolicy(bp.PolicyRequest(0.5, (1,)))
    accepted = evaluate([-0.5, 0.5], p, plan)
    assert type(accepted) is v.AcceptedArtifact
    assert verify(accepted.artifact, [-0.5, 0.5], p).max_abs_error == 0.5
    strict = bp.ResolvedPolicy(replace(p.requested, epsilon=math.nextafter(0.5, 0)))
    rejection(evaluate([-0.5, 0.5], strict, plan), "constraint.max_abs_error")
    rejection(
        verify(accepted.artifact, [-0.5, math.nextafter(0.5, math.inf)], p),
        "constraint.max_abs_error",
    )
    zero = bp.ResolvedPolicy(replace(p.requested, epsilon=0))
    rejection(evaluate([-0.5, 0.5], zero, plan), "constraint.max_abs_error")
    assert type(evaluate([0, 0], zero, plan)) is v.AcceptedArtifact


@pytest.mark.parametrize("codec", CODECS)
def test_complete_size_exact_limit_and_one_byte_above(codec):
    plan = request(codec)
    artifact = evaluate(plan=plan).artifact
    exact = policy(max_artifact_bytes=len(artifact))
    assert type(evaluate(p=exact, plan=plan)) is v.AcceptedArtifact
    assert type(verify(artifact, p=exact)) is v.ArtifactVerification
    too_small = policy(max_artifact_bytes=len(artifact) - 1)
    first = evaluate(p=too_small, plan=plan)
    rejection(first, "constraint.max_artifact_bytes")
    assert first == evaluate(p=too_small, plan=plan)
    rejection(verify(artifact, p=too_small), "constraint.max_artifact_bytes")


@pytest.mark.parametrize(
    "changes,code",
    (
        ({"predictors": ("mean",)}, "predictor_permission"),
        ({"codecs": ("varint",)}, "codec_permission"),
        ({"max_segments": 2}, "constraint.max_segments"),
        ({"min_segment_length": 2}, "constraint.min_segment_length"),
        ({"max_segment_length": 2}, "constraint.max_segment_length"),
        ({"mandatory_boundaries": (1,)}, "constraint.mandatory_boundary"),
        ({"prohibited_boundaries": (2,)}, "constraint.prohibited_boundary"),
        (
            {"explicit_partition": (bc.SegmentSpan(0, 5),)},
            "constraint.explicit_partition",
        ),
        (
            {"segmentation_strategies": ("v2-fixed",), "fixed_segment_length": 2},
            "segmentation_shape",
        ),
        (
            {"segmentation_strategies": ("v2-adaptive",), "adaptive_min_length": 4},
            "segmentation_shape",
        ),
    ),
)
def test_wire_verifiable_restrictions(changes, code):
    artifact = evaluate().artifact
    rejection(verify(artifact, p=policy(**changes)), code)


def test_represented_q_collision_does_not_prove_original_requested_q():
    artifact = evaluate().artifact
    p = bp.ResolvedPolicy(bp.PolicyRequest(0.5, (0.25000000001, 0.50000000001)))
    assert type(verify(artifact, p=p)) is v.ArtifactVerification
    rejection(evaluate(p=p), "q_permission")
    p = bp.ResolvedPolicy(bp.PolicyRequest(0.5, (1,)))
    rejection(verify(artifact, p=p), "represented_q_permission")


@pytest.mark.parametrize(
    "context",
    (
        replace(CONTEXT, dt=1),
        replace(CONTEXT, t0="other"),
        replace(CONTEXT, unit="other"),
    ),
)
def test_expected_context_mismatch(context):
    rejection(verify(evaluate().artifact, context=context), "context_mismatch")


def wire_offsets(artifact):
    return ba.inspect_v2(artifact).intervals


def overwrite(artifact, offset, fmt, value):
    result = bytearray(artifact)
    import struct

    struct.pack_into(fmt, result, offset, value)
    return bytes(result)


@pytest.mark.parametrize(
    "offset,fmt,value",
    (
        (0, "<4s", b"FAIL"),
        (4, "<H", 1),
        (4, "<H", 3),
        (12, "<I", 7),
        (16, "<I", 0),
    ),
)
def test_invalid_headers(offset, fmt, value):
    rejection(verify(overwrite(evaluate().artifact, offset, fmt, value)))


@pytest.mark.parametrize(
    "field_offset,value",
    (
        (8, 2),
        (8, 99),
        (12, math.nan),
        (16, math.inf),
        (20, -math.inf),
        (24, 0),
        (24, -1),
        (28, math.nan),
    ),
)
def test_invalid_or_unsupported_represented_metadata(field_offset, value):
    artifact = evaluate().artifact
    start = next(i.start for i in wire_offsets(artifact) if i.kind == "segment")
    rejection(
        verify(
            overwrite(
                artifact,
                start + field_offset,
                "<I" if field_offset == 8 else "<f",
                value,
            )
        )
    )


def test_reordered_segments_and_blocks_are_rejected():
    artifact = evaluate().artifact
    segments = [i for i in wire_offsets(artifact) if i.kind == "segment"]
    a, b = segments[:2]
    reordered = (
        artifact[: a.start]
        + artifact[b.start : b.end]
        + artifact[a.start : a.end]
        + artifact[b.end :]
    )
    rejection(verify(reordered), "segment_coverage")
    block = next(i for i in wire_offsets(artifact) if i.kind == "residual_block_header")
    rejection(verify(overwrite(artifact, block.start, "<I", 1)), "block_order")


@pytest.mark.parametrize("cut", (0, 1, 27, 28, -1, -4))
def test_truncated_artifacts(cut):
    rejection(verify(evaluate().artifact[:cut]))


def test_trailing_bytes_and_non_bytes_artifacts():
    artifact = evaluate().artifact
    rejection(verify(artifact + b"\0"), "trailing_bytes")
    rejection(verify(bytearray(artifact)), "bytes_type")
    rejection(verify(artifact, samples=[0] * 5), "sample_count")


@pytest.mark.parametrize(
    "codec,data",
    (
        ("varint", b"\x80\0"),
        ("varint", b"\x80"),
        ("varint", b"\0\0"),
        ("zero-run", b"\x81\0"),
        ("zero-run", b"\0\1"),
    ),
)
def test_independent_noncanonical_or_malformed_payload_rejection(codec, data):
    plan = bc.RequestedPlan(
        1, (bc.RequestedSegment(bc.SegmentSpan(0, 0), "mean", 0.25),), codec
    )
    artifact = evaluate([0], plan=plan).artifact
    block = next(i for i in wire_offsets(artifact) if i.kind == "residual_block_header")
    payload = next(i for i in wire_offsets(artifact) if i.kind == "residual_payload")
    bad = overwrite(artifact[: payload.start] + data, block.start + 8, "<I", len(data))
    first = verify(bad, [0])
    rejection(first, "invalid_payload")
    assert first == verify(bad, [0])


def test_incorrect_ledger_cannot_be_accepted(monkeypatch):
    artifact = evaluate().artifact
    ledger = copy.copy(ba.inspect_v2(artifact))
    object.__setattr__(ledger, "total_bytes", len(artifact) + 1)
    monkeypatch.setattr(ba, "inspect_v2", lambda _: ledger)
    rejection(verify(artifact), "ledger_consumption")
    failure(evaluate(), "wire_inspection")


def test_component_observed_cost_disagreement_blocks_before_decode(monkeypatch):
    original = ba.measure_components

    def incorrect(*args):
        measured = original(*args)
        return replace(measured, context_bytes=measured.context_bytes + 1)

    monkeypatch.setattr(ba, "measure_components", incorrect)
    monkeypatch.setattr(
        core,
        "decode_timeseries",
        lambda _: pytest.fail("decoded before reconciliation"),
    )
    failure(evaluate(), "cost_reconciliation")


@pytest.mark.parametrize(
    "module,name,stage",
    (
        (bi, "prepare_explicit_plan", "preparation"),
        (bi, "prepare_residual_payloads", "payloads"),
        (ba, "measure_components", "component_cost"),
        (bv, "assemble_v2", "serialization"),
        (ba, "inspect_v2", "wire_inspection"),
        (core, "decode_timeseries", "public_decode"),
    ),
)
@pytest.mark.parametrize("exception", (RuntimeError, ValueError, TypeError))
def test_unexpected_failures_are_never_infeasible_candidates(
    monkeypatch, module, name, stage, exception
):
    def broken(*args, **kwargs):
        raise exception("injected implementation failure")

    monkeypatch.setattr(module, name, broken)
    first = evaluate()
    failure(first, stage)
    assert first == evaluate()


def test_represented_validation_is_an_independent_mandatory_gate(monkeypatch):
    original = bi.prepare_explicit_plan

    def incorrect(*args):
        plan = original(*args)
        segment = replace(plan.segments[0], represented_q=0.5)
        return replace(plan, segments=(segment, *plan.segments[1:]))

    monkeypatch.setattr(bi, "prepare_explicit_plan", incorrect)
    monkeypatch.setattr(
        bi,
        "prepare_residual_payloads",
        lambda _: pytest.fail("unchecked represented plan"),
    )
    failure(evaluate(), "represented_plan")


@pytest.mark.parametrize(
    "values,q,code", (([1e100], 1, "binary32"), ([-1e10, 1e10], 1, "integer_range"))
)
def test_known_numeric_infeasibility_is_plan_rejection(values, q, code):
    plan = bc.RequestedPlan(
        len(values),
        (bc.RequestedSegment(bc.SegmentSpan(0, len(values) - 1), "mean", q),),
        "raw",
    )
    p = bp.ResolvedPolicy(bp.PolicyRequest(1, (q,)))
    rejection(evaluate(values, p, plan), code)


@pytest.mark.parametrize("samples", ([], [math.nan], [True], ["1"], iter([1])))
def test_input_rejection_is_configuration_rejection(samples):
    rejection(evaluate(samples), stage=bc.RejectionStage.CONFIGURATION)


def test_unsupported_policy_and_plan_are_distinct_from_internal_failure():
    rejection(
        evaluate(p=bp.PolicyRequest(1, (1,))), stage=bc.RejectionStage.CONFIGURATION
    )
    rejection(evaluate(plan="auto"), "record_type")
    for changes in ({"threads": 2}, {"rounding": "floor"}, {"codecs": ("auto",)}):
        result = bp.resolve_policy(bp.PolicyRequest(1, (1,), **changes))
        rejection(result, stage=bc.RejectionStage.CONFIGURATION)


def test_final_decoded_values_are_checked_not_preparation_buffers(monkeypatch):
    original = core.decode_timeseries

    def corrupt(artifact):
        decoded = original(artifact)
        decoded.values[0] = math.inf
        return decoded

    monkeypatch.setattr(core, "decode_timeseries", corrupt)
    rejection(evaluate(), "nonfinite")


def test_complete_plan_and_input_deep_immutability():
    samples = [0.1, 2.3, -1.7, 4.9, 1.0, 8.0]
    result = evaluate(samples)
    plan = result.plan
    before = copy.deepcopy(plan)

    def immutable(value):
        if is_dataclass(value):
            assert not hasattr(value, "__dict__")
            for field in fields(value):
                with pytest.raises((FrozenInstanceError, AttributeError)):
                    setattr(value, field.name, getattr(value, field.name))
                immutable(getattr(value, field.name))
        elif type(value) is tuple:
            for item in value:
                immutable(item)
        else:
            assert type(value) in (str, int, float)
        hash(value)

    immutable(plan)
    samples[0] = 999
    assert plan == before
    assert result.artifact == evaluate().artifact


@pytest.mark.parametrize(
    "field_offset,fmt,value", ((8, "<I", 1), (12, "<f", 0.0), (24, "<f", 0.5))
)
def test_emitted_permitted_but_unrequested_decisions_cannot_be_accepted(
    monkeypatch, field_offset, fmt, value
):
    original = bv.assemble_v2

    def corrupt(*args):
        artifact = original(*args)
        start = next(
            i.start for i in ba.inspect_v2(artifact).intervals if i.kind == "segment"
        )
        return overwrite(artifact, start + field_offset, fmt, value)

    monkeypatch.setattr(bv, "assemble_v2", corrupt)
    failure(evaluate(), "emission_consistency")


def test_emitted_different_residual_with_same_complete_size_is_internal_failure(
    monkeypatch,
):
    original = bv.assemble_v2

    def corrupt(*args):
        artifact = original(*args)
        start = next(
            i.start
            for i in ba.inspect_v2(artifact).intervals
            if i.kind == "residual_payload"
        )
        return overwrite(artifact, start, "<i", 0)

    monkeypatch.setattr(bv, "assemble_v2", corrupt)
    failure(evaluate(), "emission_consistency")


@pytest.mark.parametrize("kind", ("prediction", "quantization", "coding"))
def test_protocol_signature_mismatch_is_internal_failure_at_composition(
    monkeypatch, kind
):
    class BadPrediction(bi.MeanPrediction):
        def fit(self):
            return bc.SourcePredictionParameters(0, 0, 0, 0)

    class BadQuantization(bi.ExplicitStepQuantization):
        def quantize(self, residuals):
            return (0,) * len(residuals)

    class BadCoding(bi.RawCoding):
        def encode(self):
            return bc.EncodedResidualPayload(1, b"\0" * 4)

    cls, protocol, name = {
        "prediction": (BadPrediction, bc.PredictionStrategy, "MeanPrediction"),
        "quantization": (
            BadQuantization,
            bc.QuantizationStrategy,
            "ExplicitStepQuantization",
        ),
        "coding": (BadCoding, bc.CodingStrategy, "RawCoding"),
    }[kind]
    assert isinstance(cls(), protocol)
    monkeypatch.setattr(bi, name, cls)
    failure(evaluate(), "payloads" if kind == "coding" else "preparation")


@pytest.mark.parametrize(
    "bad_context",
    (
        b"\xff",
        b"{}",
        b'{"sampling":{"dt":true,"t0":"t"},"unit":"u"}',
        b'{"sampling":{"dt":1,"t0":"t"},"unit":"u","unit":"v"}',
    ),
)
def test_independent_context_representation_checks(bad_context):
    artifact = evaluate().artifact
    header = list(core.FILE_HEADER_STRUCT.unpack_from(artifact))
    old_end = core.FILE_HEADER_STRUCT.size + header[3]
    header[3] = len(bad_context)
    bad = core.FILE_HEADER_STRUCT.pack(*header) + bad_context + artifact[old_end:]
    rejection(verify(bad))


def test_independent_public_decoder_failure_remains_internal(monkeypatch):
    artifact = evaluate().artifact

    def broken(_):
        raise ValueError("unexpected public decoder implementation failure")

    monkeypatch.setattr(core, "decode_timeseries", broken)
    failure(verify(artifact), "public_decode")


@pytest.mark.parametrize(
    "controls",
    (
        {"segmentation_strategies": ("v2-fixed",), "fixed_segment_length": 2},
        {
            "segmentation_strategies": ("v2-adaptive",),
            "adaptive_min_length": 2,
            "adaptive_max_length": 3,
        },
    ),
)
def test_permitted_wire_shapes_do_not_attest_segmentation_provenance(controls):
    plan = bc.RequestedPlan(
        6,
        tuple(
            bc.RequestedSegment(bc.SegmentSpan(i, i + 1), "mean", 0.25)
            for i in (0, 2, 4)
        ),
        "raw",
    )
    artifact = evaluate(plan=plan).artifact
    checked = verify(artifact, p=policy(**controls))
    assert type(checked) is v.ArtifactVerification
    assert "segmentation algorithm and adaptive MSE provenance" in checked.encoder_only


@pytest.mark.parametrize("samples", ([0, 1e200, -1e200], [1e308, 1e308]))
def test_fitting_overflow_is_known_plan_infeasibility(samples):
    plan = bc.RequestedPlan(
        len(samples),
        (bc.RequestedSegment(bc.SegmentSpan(0, len(samples) - 1), "mean", 0.25),),
        "raw",
    )
    rejection(evaluate(samples, plan=plan), "statistics_domain")


def test_unknown_fitting_failure_is_internal(monkeypatch):
    def broken(_):
        raise ValueError("unexpected fitting implementation failure")

    monkeypatch.setattr(core, "compute_stats", broken)
    failure(evaluate(), "preparation")


@pytest.mark.parametrize("codec", CODECS)
def test_mixed_plan_decoder_autonomy_in_separate_process(tmp_path, codec):
    accepted = evaluate(plan=request(codec))
    root = str(Path(core.__file__).resolve().parents[1])
    program = (
        "import sys,json; sys.path.insert(0," + repr(root) + "); "
        "from lasagna2 import decode_timeseries; "
        "s=decode_timeseries(sys.stdin.buffer.read()); "
        "assert not any(k.startswith('lasagna2._balance') for k in sys.modules); "
        "print(json.dumps([s.values,s.dt,s.t0,s.unit]))"
    )
    child = subprocess.run(
        [sys.executable, "-I", "-c", program],
        input=accepted.artifact,
        cwd=tmp_path,
        capture_output=True,
        check=True,
        timeout=30,
    )
    verified = verify(accepted.artifact)
    assert json.loads(child.stdout) == [
        list(verified.reconstructed),
        CONTEXT.dt,
        CONTEXT.t0,
        CONTEXT.unit,
    ]


@pytest.mark.parametrize(
    "codec,cls",
    (
        ("raw", bi.RawCoding),
        ("varint", bi.VarintCoding),
        ("zero-run", bi.ZeroRunCoding),
    ),
)
def test_independent_unknown_coder_failure_is_internal(monkeypatch, codec, cls):
    artifact = evaluate(plan=request(codec)).artifact

    def broken(*args):
        raise ValueError("unexpected coding implementation failure")

    monkeypatch.setattr(cls, "decode", broken)
    failure(verify(artifact), "wire_inspection")


# M002-G1: this oracle uses integer ratios and cross products, independently of
# the implementation's Fraction subtraction and float diagnostic conversion.
def g1_error_ratio(original, observed):
    a, b = original.as_integer_ratio()
    c, d = observed.as_integer_ratio()
    return abs(a * d - c * b), b * d


def g1_within(samples, reconstructed, epsilon):
    p, q = epsilon.as_integer_ratio()
    return all(
        n * q <= p * d
        for n, d in map(lambda pair: g1_error_ratio(*pair), zip(samples, reconstructed))
    )


def g1_request(count, codec, q=1):
    return bc.RequestedPlan(
        count, (bc.RequestedSegment(bc.SegmentSpan(0, count - 1), "mean", q),), codec
    )


def g1_wire(codec, count, mean=0.0):
    """Independent native V2 fixture, with zero residuals and no balance assembler."""
    import struct

    context = b'{"sampling":{"dt":1,"t0":"1970-01-01T00:00:00Z"},"unit":"unknown"}'
    payload = {
        "raw": b"\0" * (4 * count),
        "varint": b"\0" * count,
        "zero-run": b"\x01" * count,
    }[codec]
    assert count < 3  # Individual zero tokens are canonical for these fixtures.
    return (
        struct.pack("<4sHHIIIII", b"LSG2", 2, 0, len(context), count, 1, 0, 0)
        + context
        + struct.pack("<IIIfffff", 0, count - 1, 0, mean, 0, 0, 1, 0)
        + struct.pack("<IIII", CODECS.index(codec), 0, 0, 0)
        + struct.pack("<III", 0, count, len(payload))
        + payload
    )


@pytest.mark.parametrize("codec", CODECS)
@pytest.mark.parametrize(
    "samples,epsilon,decoded",
    (
        ([2**53 + 1], 0, (float(2**53),)),
        ([-(2**-149), 1.0], 0.5, (0.5, 0.5)),
        ([2**53 + 1], 1, (float(2**53),)),
        ([2**53 + 1], 2, (float(2**53),)),
        ([-0.5, 0.5], 0.5, (0.0, 0.0)),
        ([-0.5, 0.5], math.nextafter(0.5, 0), (0.0, 0.0)),
        ([-0.5, 0.5], math.nextafter(0.5, math.inf), (0.0, 0.0)),
        ([0, -0.0], 0, (0.0, 0.0)),
        ([0, 2**-1074], 0, (0.0, 0.0)),
        ([0, 2**-1074], 2**-1074, (0.0, 0.0)),
        ([0, 2**-149], 2**-149, (0.0, 0.0)),
    ),
)
def test_g01_ordinary_evaluation_and_verification_exact_oracle(
    codec, samples, epsilon, decoded
):
    p = bp.ResolvedPolicy(bp.PolicyRequest(epsilon, (1,)))
    requested = g1_request(len(samples), codec)
    eligible = g1_within(samples, decoded, epsilon)
    result = v.evaluate_explicit_plan(samples, p, requested)
    if eligible:
        assert type(result) is v.AcceptedArtifact, result
        assert tuple(core.decode_timeseries(result.artifact).values) == decoded
        artifact = result.artifact
    else:
        rejection(result, "constraint.max_abs_error")
        # Assemble even an ineligible plan outside the evaluator, to exercise
        # independent verification without depending on acceptance/preparation.
        artifact = g1_wire(codec, len(samples), decoded[0])
    checked = v.verify_artifact(artifact, samples, v.ExpectedContext(), p)
    if eligible:
        assert type(checked) is v.ArtifactVerification, checked
        assert checked.reconstructed == decoded
        for original, observed in zip(samples, decoded):
            n, d = g1_error_ratio(original, observed)
            a, b = checked.max_abs_error.as_integer_ratio()
            assert a * d >= n * b  # No understated diagnostic.
        assert checked.max_abs_error <= epsilon
    else:
        rejection(checked, "constraint.max_abs_error")
    assert bs.ValidatedInput(tuple(samples)).samples == tuple(samples)
    assert tuple(type(x) for x in bs.ValidatedInput(tuple(samples)).samples) == tuple(
        type(x) for x in samples
    )


@pytest.mark.parametrize("codec", CODECS)
@pytest.mark.parametrize(
    "original,epsilon,eligible",
    (
        (sys.float_info.max, sys.float_info.max, True),
        (-sys.float_info.max, sys.float_info.max, True),
        (int(sys.float_info.max), sys.float_info.max, True),
        (2**53 + 1, 2**53, False),
        (2**53 + 1, 2**53 + 1, True),
        (-(2**-1074), 0, False),
        (-0.0, 0, True),
    ),
)
def test_g01_independently_assembled_extremes(codec, original, epsilon, eligible):
    artifact = g1_wire(codec, 1)
    p = bp.ResolvedPolicy(bp.PolicyRequest(epsilon, (1,)))
    assert g1_within([original], [0.0], epsilon) is eligible
    checked = v.verify_artifact(artifact, [original], v.ExpectedContext(), p)
    if eligible:
        assert type(checked) is v.ArtifactVerification, checked
        n, d = g1_error_ratio(original, 0.0)
        a, b = checked.max_abs_error.as_integer_ratio()
        assert a * d >= n * b
        if checked.max_abs_error:
            # The immediately preceding float is too small: least upper bound.
            a, b = math.nextafter(checked.max_abs_error, 0).as_integer_ratio()
            assert a * d < n * b
    else:
        rejection(checked, "constraint.max_abs_error")


@pytest.mark.parametrize("codec", CODECS)
def test_g01_diagnostic_rounds_up_without_rejecting_exact_integer_boundary(codec):
    original = 2**53 + 1
    p = bp.ResolvedPolicy(bp.PolicyRequest(original, (1,)))
    checked = v.verify_artifact(g1_wire(codec, 1), [original], v.ExpectedContext(), p)
    assert type(checked) is v.ArtifactVerification
    assert checked.max_abs_error == float(2**53 + 2)
    assert checked.max_abs_error > p.effective.epsilon
    # The upper-bound diagnostic can exceed epsilon at an eligible exact
    # integer boundary. Only the exact predicate certifies fidelity.
    assert g1_within([original], checked.reconstructed, p.effective.epsilon)


@pytest.mark.parametrize(
    "fault",
    (
        "P-count",
        "P-container",
        "P-bool",
        "P-nonfinite",
        "P-values",
        "P-domain",
        "P-record",
        "P-forged-record",
        "P-declaration",
        "P-reset",
        "Q-count",
        "Q-container",
        "Q-bool",
        "Q-float",
        "Q-range",
        "Q-values",
        "Q-reconstruction",
        "Q-nonfinite",
        "Q-declaration",
        "Q-raised-contract",
        "C-record",
        "C-forged-record",
        "C-count",
        "C-bool",
        "C-declaration",
        "S-partition",
    ),
)
def test_g02_invalid_ingredient_output_is_failure_at_evaluator_boundary(
    monkeypatch, fault
):
    if fault.startswith("P-"):
        if fault == "P-record":
            monkeypatch.setattr(bi.MeanPrediction, "fit", lambda *_: (0, 0, 0, 0))
        elif fault == "P-forged-record":
            record = bc.SourcePredictionParameters(0, 0, 0, 0)
            object.__setattr__(record, "mean", True)
            monkeypatch.setattr(bi.MeanPrediction, "fit", lambda *_: record)
        elif fault == "P-declaration":
            declaration = copy.copy(bi.MeanPrediction.declaration)
            object.__setattr__(declaration, "state_scope", bc.StateScope.STREAM)
            monkeypatch.setattr(bi.MeanPrediction, "declaration", declaration)
        elif fault == "P-reset":
            monkeypatch.setattr(bi.MeanPrediction, "reset", lambda *_: True)
        else:
            output = {
                "P-count": (),
                "P-container": [0, 0],
                "P-bool": (True, True),
                "P-nonfinite": (math.inf, 0),
                "P-values": (1, 1),
                "P-domain": (1e300, 0),
            }[fault]
            monkeypatch.setattr(bi.MeanPrediction, "predict", lambda *_: output)
    elif fault.startswith("Q-"):
        if fault == "Q-reconstruction":
            monkeypatch.setattr(
                bi.ExplicitStepQuantization, "reconstruct", lambda *a, **k: (1, 1)
            )
        elif fault == "Q-nonfinite":
            monkeypatch.setattr(
                bi.ExplicitStepQuantization,
                "reconstruct",
                lambda *a, **k: (math.inf, 0),
            )
        elif fault == "Q-declaration":
            monkeypatch.setattr(bi.ExplicitStepQuantization, "declaration", "invalid")
        elif fault == "Q-raised-contract":

            def broken(*args, **kwargs):
                # Even a familiar numerical code is internal when an arbitrary
                # ingredient raises an ordinary ContractError.
                raise bc.ContractError("integer_range", "quantized", "injected")

            monkeypatch.setattr(bi.ExplicitStepQuantization, "quantize", broken)
        else:
            output = {
                "Q-count": (),
                "Q-container": [0, 0],
                "Q-bool": (True, True),
                "Q-float": (0.0, 0.0),
                "Q-range": (bc.INT32_MAX + 1, 0),
                "Q-values": (1, 1),
            }[fault]
            monkeypatch.setattr(
                bi.ExplicitStepQuantization, "quantize", lambda *a, **k: output
            )
    elif fault.startswith("C-"):
        if fault == "C-declaration":
            monkeypatch.setattr(bi.RawCoding, "declaration", None)
        elif fault == "C-bool":
            monkeypatch.setattr(bi.RawCoding, "decode", lambda *_: (True, True))
        else:
            payload = bc.EncodedResidualPayload(
                1 if fault == "C-count" else 2, b"\0" * 8
            )
            if fault == "C-forged-record":
                object.__setattr__(payload, "data", bytearray(payload.data))
            monkeypatch.setattr(
                bi.RawCoding,
                "encode",
                lambda *_: b"invalid" if fault == "C-record" else payload,
            )
    else:
        original = bi.prepare_explicit_plan

        class BadSegmentation:
            declaration = bi.FixedSegmentation(2).declaration

            def reset(self):
                pass

            def propose(self, values):
                return (bc.SegmentSpan(1, 1),)

        def prepare(samples, requested):
            bi.propose_spans(samples, BadSegmentation())
            return original(samples, requested)

        monkeypatch.setattr(bi, "prepare_explicit_plan", prepare)
    result = v.evaluate_explicit_plan(
        [0, 0], bp.ResolvedPolicy(bp.PolicyRequest(0, (1,))), g1_request(2, "raw")
    )
    expected_stage = (
        "payloads"
        if fault.startswith("C-")
        else "represented_plan" if fault == "Q-values" else "preparation"
    )
    failure(result, expected_stage)


@pytest.mark.parametrize(
    "substitution", ("S", "P", "Q", "Q-collision", "C", "N", "unchanged")
)
def test_g03_preparation_must_retain_original_request(monkeypatch, substitution):
    requested = g1_request(2, "raw")
    p = bp.ResolvedPolicy(bp.PolicyRequest(0, (1, 2, 1.00000000001)))
    substitutions = {
        "S": bc.RequestedPlan(
            2,
            tuple(
                bc.RequestedSegment(bc.SegmentSpan(i, i), "mean", 1) for i in range(2)
            ),
            "raw",
        ),
        "P": replace(
            requested, segments=(replace(requested.segments[0], predictor="linear"),)
        ),
        "Q": replace(
            requested, segments=(replace(requested.segments[0], requested_q=2),)
        ),
        "Q-collision": replace(
            requested,
            segments=(replace(requested.segments[0], requested_q=1.00000000001),),
        ),
        "C": replace(requested, codec="varint"),
        "N": g1_request(1, "raw"),
        "unchanged": copy.deepcopy(requested),
    }
    original = bi.prepare_explicit_plan

    def prepare(samples, caller_request):
        assert caller_request == requested
        alternative = substitutions[substitution]
        return original(samples[: alternative.sample_count], alternative)

    monkeypatch.setattr(bi, "prepare_explicit_plan", prepare)
    if substitution != "unchanged":
        monkeypatch.setattr(
            bs,
            "check_explicit_plan",
            lambda *a, **k: pytest.fail("request integrity gate was bypassed"),
        )
    result = v.evaluate_explicit_plan([0, 0], p, requested)
    if substitution == "unchanged":
        assert type(result) is v.AcceptedArtifact, result
        assert result.plan.requested == requested
    else:
        failure(result, "request_integrity")


@pytest.mark.parametrize("codec", CODECS)
def test_g01_eligible_extreme_integer_boundary_can_have_infinite_diagnostic(codec):
    original = int(sys.float_info.max) + 1
    epsilon = original + 1
    # Both built-in integers remain in the existing accepted numeric domain.
    # The exact error is max_binary64 + 1 + 2**-149, below epsilon.
    artifact = g1_wire(codec, 1, -(2**-149))
    p = bp.ResolvedPolicy(bp.PolicyRequest(epsilon, (1,)))
    assert g1_within([original], core.decode_timeseries(artifact).values, epsilon)
    result = v.verify_artifact(artifact, [original], v.ExpectedContext(), p)
    assert type(result) is v.ArtifactVerification, result
    assert result.max_abs_error == math.inf


@pytest.mark.parametrize(
    "field,value",
    (
        ("quant_step_Q", 2**-149),
        ("mean", True),
        ("mean", math.inf),
        ("seed_value", -0.0),
    ),
)
def test_g02_invalid_representer_output_is_internal_before_numeric_preflight(
    monkeypatch, field, value
):
    original = core._round_segment_entry_v2

    def corrupt(entry):
        entry = original(entry)
        return replace(entry, **{field: value})

    monkeypatch.setattr(core, "_round_segment_entry_v2", corrupt)
    p = bp.ResolvedPolicy(bp.PolicyRequest(1, (1,)))
    # Valid Q would yield two legal residuals. A substituted tiny Q would
    # incorrectly look like input-dependent int32 infeasibility if unchecked.
    failure(v.evaluate_explicit_plan([0, 1], p, g1_request(2, "raw")), "preparation")
