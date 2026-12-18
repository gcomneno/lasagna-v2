"""M002-E explicit native V2 serialization and unchanged public interoperability."""

import copy
import json
import math
import struct
from dataclasses import FrozenInstanceError, replace

import pytest

from lasagna2 import _balance_contracts as bc
from lasagna2 import _balance_ingredients as bi
from lasagna2 import _balance_v2 as bv
from lasagna2 import core

CONTEXT = b'{"sampling":{"dt":0.125,"t0":"2026-12-16"},"unit":"test"}'
CODECS = ("raw", "varint", "zero-run")


def explicit(codec="raw", residuals=((0,),), predictors=None, steps=None):
    decisions = []
    segments = []
    start = 0
    for index, values in enumerate(residuals):
        predictor = "mean" if predictors is None else predictors[index]
        q = 0.25 if steps is None else steps[index]
        decision = bc.RequestedSegment(
            bc.SegmentSpan(start, start + len(values) - 1), predictor, q
        )
        parameters = bc.RepresentedPredictorParameters(8.0, 2.0, 10.0, -0.0)
        decisions.append(decision)
        segments.append(
            bc.ResolvedSegment(
                decision,
                bc.SourcePredictionParameters(8.0, 2.0, 10.0, -0.0),
                parameters,
                q,
                values,
            )
        )
        start += len(values)
    return bc.ExplicitPlan(
        bc.RequestedPlan(start, tuple(decisions), codec), tuple(segments)
    )


def blocks_for(plan):
    return tuple(
        bv.ResidualBlock(index, plan.codec, payload)
        for index, payload in enumerate(bi.prepare_residual_payloads(plan))
    )


def alter_segment(plan, **changes):
    return replace(
        plan, segments=(replace(plan.segments[0], **changes), *plan.segments[1:])
    )


def forged(record, **changes):
    """Simulate corrupted records at the serialization boundary, without mutation."""
    result = copy.copy(record)
    for name, value in changes.items():
        object.__setattr__(result, name, value)
    return result


@pytest.mark.parametrize("codec", CODECS)
@pytest.mark.parametrize("predictor", ("mean", "linear"))
def test_singleton_explicit_plan_is_decoded_by_public_decoder(codec, predictor):
    plan = explicit(codec, ((-3,),), (predictor,))
    blocks = blocks_for(plan)
    artifact = bv.assemble_v2(plan, blocks, CONTEXT)
    assert type(artifact) is bytes
    expected_prediction = 8.0 if predictor == "mean" else 10.0
    decoded = core.decode_timeseries(artifact)
    assert decoded.values == [expected_prediction - 3 * 0.25]
    assert (decoded.dt, decoded.t0, decoded.unit) == (0.125, "2026-12-16", "test")
    assert artifact == bv.assemble_v2(plan, blocks, CONTEXT)


def test_exact_v2_header_table_section_block_and_raw_payload_layout():
    plan = explicit(residuals=((bc.INT32_MIN, bc.INT32_MAX), (0,)))
    blocks = blocks_for(plan)
    artifact = bv.assemble_v2(plan, blocks, CONTEXT)
    expected = (
        struct.pack("<4sHHIIIII", b"LSG2", 2, 0, len(CONTEXT), 3, 2, 0, 0)
        + CONTEXT
        + struct.pack("<IIIfffff", 0, 1, 0, 8, 2, 10, 0.25, -0.0)
        + struct.pack("<IIIfffff", 2, 2, 0, 8, 2, 10, 0.25, -0.0)
        + struct.pack("<IIII", 0, 0, 0, 0)
        + struct.pack("<IIIii", 0, 2, 8, bc.INT32_MIN, bc.INT32_MAX)
        + struct.pack("<IIIi", 1, 1, 4, 0)
    )
    assert artifact == expected
    assert core.FILE_HEADER_STRUCT.size == 28
    assert core.SEGMENT_ENTRY_V2_STRUCT.size == 32
    assert core.RESIDUAL_SECTION_HEADER_STRUCT.size == 16
    assert core.RESIDUAL_BLOCK_HEADER_STRUCT.size == 12


@pytest.mark.parametrize("predictor", ("mean", "linear"))
def test_all_represented_metadata_including_inactive_fields_seed_and_signed_zero(
    predictor,
):
    plan = explicit(predictors=(predictor,))
    parameters = bc.RepresentedPredictorParameters(-0.0, -0.0, 0.0, -0.0)
    plan = alter_segment(plan, represented=parameters)
    artifact = bv.assemble_v2(plan, blocks_for(plan), CONTEXT)
    start = core.FILE_HEADER_STRUCT.size + len(CONTEXT)
    entry = artifact[start : start + core.SEGMENT_ENTRY_V2_STRUCT.size]
    assert entry == struct.pack(
        "<IIIfffff",
        0,
        0,
        0 if predictor == "mean" else 1,
        -0.0,
        -0.0,
        0.0,
        0.25,
        -0.0,
    )
    unpacked = core.SEGMENT_ENTRY_V2_STRUCT.unpack(entry)
    assert tuple(math.copysign(1, value) for value in unpacked[3:]) == (
        -1,
        -1,
        1,
        1,
        -1,
    )


@pytest.mark.parametrize("codec", CODECS)
def test_subnormal_positive_q_is_preserved_in_wire_and_public_reconstruction(codec):
    plan = explicit(codec, ((1, -1),), steps=(2**-149,))
    plan = alter_segment(
        plan, represented=bc.RepresentedPredictorParameters(0, 0, 0, -0.0)
    )
    artifact = bv.assemble_v2(plan, blocks_for(plan), CONTEXT)
    start = core.FILE_HEADER_STRUCT.size + len(CONTEXT)
    assert artifact[start + 24 : start + 28] == b"\x01\0\0\0"
    assert core.decode_timeseries(artifact).values == [2**-149, -(2**-149)]


@pytest.mark.parametrize("codec", CODECS)
def test_mixed_predictors_and_explicit_q_and_segment_local_coordinates(codec):
    plan = explicit(
        codec,
        ((-2, 2), (0, 1, -1), (3,)),
        ("mean", "linear", "mean"),
        (0.25, 0.5, 2.0),
    )
    blocks = blocks_for(plan)
    before = copy.deepcopy((plan, blocks))
    artifact = bv.assemble_v2(plan, blocks, CONTEXT)
    assert core.decode_timeseries(artifact).values == [7.5, 8.5, 10.0, 12.5, 13.5, 14.0]
    assert (plan, blocks) == before
    assert hash((plan, blocks)) == hash(before)
    assert bv.assemble_v2(plan, blocks, CONTEXT) == artifact


@pytest.mark.parametrize("codec", CODECS)
def test_zero_run_state_resets_at_each_segment_for_every_codec(codec):
    plan = explicit(codec, ((0, 0), (0,), (0, 0, 0)))
    blocks = blocks_for(plan)
    artifact = bv.assemble_v2(plan, blocks, CONTEXT)
    assert core.decode_timeseries(artifact).values == [8] * 6
    if codec == "zero-run":
        assert tuple(b.payload.data for b in blocks) == (b"\1\1", b"\1", b"\0\3")
        assert (
            b"".join(b.payload.data for b in blocks)
            != bi.ZeroRunCoding().encode((0,) * 6).data
        )


@pytest.mark.parametrize("codec", CODECS)
@pytest.mark.parametrize("predictor", ("mean", "linear"))
@pytest.mark.parametrize("q", (0.25, 0.1))
@pytest.mark.parametrize("length", (1, 3, 20))
def test_equivalent_public_v2_configurations_are_byte_identical(
    codec, predictor, q, length
):
    values = [0.1, 2.3, -1.7, 4.9, 1.0, 1.0, 1.0, 2.0, 0.0]
    ts = core.TimeSeries(values, dt=0.125, t0="inizio Ω", unit="µm/秒")
    spans = bi.FixedSegmentation(length).propose(values)
    requested = bc.RequestedPlan(
        len(values),
        tuple(bc.RequestedSegment(span, predictor, q) for span in spans),
        codec,
    )
    plan = bi.prepare_explicit_plan(values, requested)
    artifact = bv.assemble_v2(plan, blocks_for(plan), core.build_context_json(ts))
    # C_Q=0 selects Q_MIN. C_Q=q would select a variance-derived step instead.
    reference = core.encode_timeseries_v2(
        ts,
        segment_mode="fixed",
        segment_length=length,
        predictor=predictor,
        C_Q=0,
        Q_MIN=q,
        residual_coding=codec,
        min_segment_length=32,
        max_segment_length=128,
        mse_threshold=0.5,
    )
    assert artifact == reference
    assert core.decode_timeseries(artifact) == core.decode_timeseries(reference)


def test_unicode_serialized_context_is_preserved_without_reserialization():
    context = json.dumps(
        {"sampling": {"dt": 0.5, "t0": "Ω"}, "unit": "µm/秒"},
        ensure_ascii=False,
        indent=2,
    ).encode("utf-8")
    plan = explicit()
    artifact = bv.assemble_v2(plan, blocks_for(plan), context)
    assert (
        artifact[
            core.FILE_HEADER_STRUCT.size : core.FILE_HEADER_STRUCT.size + len(context)
        ]
        == context
    )
    decoded = core.decode_timeseries(artifact)
    assert (decoded.dt, decoded.t0, decoded.unit) == (0.5, "Ω", "µm/秒")


@pytest.mark.parametrize("field", ("mean", "slope", "intercept", "seed", "q"))
@pytest.mark.parametrize("value", (0.1, 1.00000001, 1e100, 1e-300))
def test_noncanonical_represented_binary32_is_rejected_without_rounding(field, value):
    plan = explicit()
    if field == "q":
        plan = alter_segment(plan, represented_q=value)
    else:
        plan = alter_segment(
            plan, represented=replace(plan.segments[0].represented, **{field: value})
        )
    blocks = blocks_for(plan)
    before = repr(plan)
    with pytest.raises(bc.ContractError, match="binary32"):
        bv.assemble_v2(plan, blocks, CONTEXT)
    assert repr(plan) == before


@pytest.mark.parametrize("field", ("mean", "slope", "intercept", "seed", "q"))
@pytest.mark.parametrize("value", (math.nan, math.inf, True, "1"))
def test_corrupt_represented_metadata_is_rechecked_at_boundary(field, value):
    plan = explicit()
    blocks = blocks_for(plan)
    if field == "q":
        segment = forged(plan.segments[0], represented_q=value)
    else:
        parameters = forged(plan.segments[0].represented, **{field: value})
        segment = forged(plan.segments[0], represented=parameters)
    with pytest.raises(bc.ContractError):
        bv.assemble_v2(forged(plan, segments=(segment,)), blocks, CONTEXT)


@pytest.mark.parametrize("q", (0, -0.0, -1))
def test_invalid_represented_q_is_rejected_at_boundary(q):
    plan = explicit()
    blocks = blocks_for(plan)
    with pytest.raises(bc.ContractError):
        bv.assemble_v2(
            forged(plan, segments=(forged(plan.segments[0], represented_q=q),)),
            blocks,
            CONTEXT,
        )


@pytest.mark.parametrize(
    "context",
    (
        b"",
        b"{}",
        b"[]",
        b"null",
        b"\xff",
        b"{",
        CONTEXT + b"x",
        CONTEXT.replace(b"0.125", b"NaN"),
        CONTEXT.replace(b"0.125", b"1e999"),
        CONTEXT.replace(b"0.125", b"true"),
        CONTEXT.replace(b"0.125", b"0"),
        CONTEXT.replace(b"0.125", b'"1"'),
        CONTEXT.replace(b'"test"', b'""'),
        CONTEXT.replace(b'"test"', b'"\\ud800"'),
        CONTEXT.replace(b'"unit":"test"', b'"unit":"test","unit":"other"'),
        CONTEXT.replace(b'"sampling":{', b'"sampling":['),
        bytearray(CONTEXT),
        None,
    ),
)
def test_invalid_context_representation_is_rejected(context):
    plan = explicit()
    with pytest.raises(bc.ContractError):
        bv.assemble_v2(plan, blocks_for(plan), context)


@pytest.mark.parametrize("codec", CODECS)
def test_payload_counts_identities_and_order_are_explicit_and_checked(codec):
    plan = explicit(codec, ((1,), (-2,)))
    blocks = blocks_for(plan)
    bad_cases = (
        (blocks[:-1], "payload_count"),
        (blocks + (blocks[0],), "payload_count"),
        (blocks[::-1], "block_order"),
        ((blocks[0], replace(blocks[1], segment_id=0)), "block_order"),
        (
            (
                replace(blocks[0], codec=CODECS[(CODECS.index(codec) + 1) % 3]),
                blocks[1],
            ),
            "codec_identity",
        ),
        (
            (
                replace(
                    blocks[0], payload=replace(blocks[0].payload, residual_count=2)
                ),
                blocks[1],
            ),
            "residual_count",
        ),
    )
    for bad, code in bad_cases:
        with pytest.raises(bc.ContractError, match=code):
            bv.assemble_v2(plan, bad, CONTEXT)


@pytest.mark.parametrize("codec", CODECS)
def test_payload_values_must_equal_plan_integers(codec):
    plan = explicit(codec, ((1, -2, 0),))
    other = explicit(codec, ((1, -3, 0),))
    with pytest.raises(bc.ContractError, match="residual_values"):
        bv.assemble_v2(plan, blocks_for(other), CONTEXT)


@pytest.mark.parametrize(
    "codec,data,count",
    (
        ("raw", b"\0", 1),
        ("raw", b"\0" * 8, 1),
        ("varint", b"\x80", 1),
        ("varint", b"\x80\0", 1),
        ("varint", b"\0\0", 1),
        ("varint", b"\x80" * 11, 1),
        ("varint", core._encode_varint(2**32), 1),
        ("zero-run", b"\0", 1),
        ("zero-run", b"\0\0", 1),
        ("zero-run", b"\0\2", 2),
        ("zero-run", b"\0\4", 3),
        ("zero-run", b"\1\1\1", 3),
        ("zero-run", b"\0\3\1", 3),
        ("zero-run", b"\x81\0", 1),
        ("zero-run", core._encode_varint(2**32 + 1), 1),
    ),
)
def test_invalid_unsupported_noncanonical_and_trailing_payload_bytes(
    codec, data, count
):
    plan = explicit(codec, ((0,) * count,))
    block = bv.ResidualBlock(0, codec, bc.EncodedResidualPayload(count, data))
    diagnostics = []
    for _ in range(2):
        with pytest.raises(bc.ContractError) as caught:
            bv.assemble_v2(plan, (block,), CONTEXT)
        diagnostics.append((str(caught.value), caught.value.violations))
        assert caught.value.violations[0].code == "invalid_payload"
    assert diagnostics[0] == diagnostics[1]


def test_legacy_varint_trailing_byte_permissiveness_remains_unchanged():
    assert core.decode_int_list_varint(b"\0\xff", 1) == [0]
    plan = explicit("varint")
    block = bv.ResidualBlock(0, "varint", bc.EncodedResidualPayload(1, b"\0\xff"))
    with pytest.raises(bc.ContractError, match="invalid_payload"):
        bv.assemble_v2(plan, (block,), CONTEXT)


@pytest.mark.parametrize("data", (b"", bytearray(b"x")))
def test_corrupt_payload_container_and_empty_payload_are_rechecked(data):
    plan = explicit()
    blocks = blocks_for(plan)
    bad = forged(blocks[0], payload=forged(blocks[0].payload, data=data))
    with pytest.raises(bc.ContractError):
        bv.assemble_v2(plan, (bad,), CONTEXT)


@pytest.mark.parametrize(
    "sample_count,spans",
    (
        (3, ((0, 0), (2, 2))),
        (3, ((0, 1), (1, 2))),
        (3, ((0, 0), (1, 1))),
        (1, ((0, 0), (1, 1))),
    ),
)
def test_corrupt_partition_and_sample_count_are_not_repaired(sample_count, spans):
    plan = explicit(residuals=((0,), (0,)))
    blocks = blocks_for(plan)
    requests = tuple(
        forged(s, span=bc.SegmentSpan(*span))
        for s, span in zip(plan.requested.segments, spans)
    )
    bad = forged(
        plan,
        requested=forged(plan.requested, sample_count=sample_count, segments=requests),
    )
    with pytest.raises(bc.ContractError):
        bv.assemble_v2(bad, blocks, CONTEXT)


def test_corrupt_segment_count_and_residual_integer_domain_are_rejected():
    plan = explicit(residuals=((0,), (0,)))
    blocks = blocks_for(plan)
    for bad in (
        forged(plan, segments=plan.segments[:1]),
        forged(
            plan,
            segments=(
                forged(plan.segments[0], residuals=(bc.INT32_MAX + 1,)),
                plan.segments[1],
            ),
        ),
    ):
        with pytest.raises(bc.ContractError):
            bv.assemble_v2(bad, blocks, CONTEXT)


@pytest.mark.parametrize(
    "field,value",
    (
        ("segment_id", -1),
        ("segment_id", 2**32),
        ("segment_id", True),
        ("codec", "auto"),
        ("codec", 0),
        ("payload", b"x"),
    ),
)
def test_invalid_wire_block_fields(field, value):
    plan = explicit()
    blocks = blocks_for(plan)
    with pytest.raises(bc.ContractError):
        bv.assemble_v2(plan, (forged(blocks[0], **{field: value}),), CONTEXT)


@pytest.mark.parametrize(
    "limit,value",
    (
        ("MAX_POINTS", 1),
        ("MAX_SEGMENTS", 1),
        ("MAX_SEGMENT_POINTS", 1),
        ("MAX_RESIDUAL_BLOCK_BYTES", 1),
        ("MAX_INPUT_BYTES", 1),
        ("MAX_CONTEXT_BYTES", 1),
        ("UINT32_MAX", 1),
    ),
)
def test_structural_limits_and_payload_length_overflow_without_large_allocations(
    monkeypatch, limit, value
):
    plan = explicit(residuals=((0, 0), (0,)))
    blocks = blocks_for(plan)
    monkeypatch.setattr(core, limit, value)
    with pytest.raises(bc.ContractError):
        bv.assemble_v2(plan, blocks, CONTEXT)


def test_context_depth_limit_is_checked_before_json_parsing(monkeypatch):
    plan = explicit()
    blocks = blocks_for(plan)
    context = (
        CONTEXT[:-1]
        + b',"extra":'
        + b"[" * (core.MAX_CONTEXT_DEPTH + 1)
        + b"0"
        + b"]" * (core.MAX_CONTEXT_DEPTH + 1)
        + b"}"
    )

    def forbidden(*args, **kwargs):
        pytest.fail("JSON parsed before checking depth")

    monkeypatch.setattr(bv.json, "loads", forbidden)
    with pytest.raises(bc.ContractError, match="context_representation"):
        bv.assemble_v2(plan, blocks, context)


def test_assembly_does_not_invoke_spq_preparation_public_encoders_or_certification(
    monkeypatch,
):
    plan = explicit("zero-run", ((0, 0, 0),))
    blocks = blocks_for(plan)
    expected = bv.assemble_v2(plan, blocks, CONTEXT)

    def forbidden(*args, **kwargs):
        pytest.fail("assembler executed a numerical decision or certification")

    for name in (
        "compute_stats",
        "predict_mean_const",
        "predict_linear",
        "_quantize_residuals_at_step",
        "quantize_residuals",
        "_round_segment_entry_v2",
        "encode_timeseries",
        "encode_timeseries_v1",
        "encode_timeseries_v2",
        "decode_timeseries",
        "segment_series_fixed_length",
        "segment_series_adaptive",
    ):
        monkeypatch.setattr(core, name, forbidden)
    monkeypatch.setattr(bi, "prepare_explicit_plan", forbidden)
    monkeypatch.setattr(bi, "prepare_residual_payloads", forbidden)
    monkeypatch.setattr(bc, "VerifiedArtifact", forbidden)
    monkeypatch.setattr(bc, "VerificationEvidence", forbidden)
    assert bv.assemble_v2(plan, blocks, CONTEXT) == expected
    assert plan.segments[0].residuals == (0, 0, 0)
    with pytest.raises(FrozenInstanceError):
        blocks[0].segment_id = 1


@pytest.mark.parametrize(
    "target,value", (("plan", None), ("blocks", []), ("blocks", (b"x",)))
)
def test_untyped_boundary_inputs_are_rejected(target, value):
    plan = explicit()
    blocks = blocks_for(plan)
    with pytest.raises(bc.ContractError):
        bv.assemble_v2(
            value if target == "plan" else plan,
            value if target == "blocks" else blocks,
            CONTEXT,
        )


def test_payload_wire_length_overflow_is_checked_without_allocating_large_bytes(
    monkeypatch,
):
    plan = explicit(residuals=((0, 0),))
    payload = blocks_for(plan)[0].payload
    monkeypatch.setattr(core, "UINT32_MAX", len(payload.data) - 1)
    with pytest.raises(bc.ContractError) as caught:
        bv.ResidualBlock(0, "raw", payload)
    assert caught.value.violations[0].path == "block.byte_length"


def test_complete_size_limit_is_checked_before_payload_decoding(monkeypatch):
    plan = explicit()
    blocks = blocks_for(plan)

    def forbidden(*args, **kwargs):
        pytest.fail("oversized components were decoded before size validation")

    monkeypatch.setattr(bi.RawCoding, "decode", forbidden)
    monkeypatch.setattr(core, "MAX_INPUT_BYTES", 1)
    with pytest.raises(bc.ContractError, match="artifact.byte_count"):
        bv.assemble_v2(plan, blocks, CONTEXT)
