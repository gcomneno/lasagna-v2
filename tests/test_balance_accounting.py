"""M002-E complete component costs and independent, bounded native V2 ledgers."""

import copy
import struct
from dataclasses import FrozenInstanceError, fields, is_dataclass, replace
from enum import Enum

import pytest

from lasagna2 import _balance_accounting as ba
from lasagna2 import _balance_contracts as bc
from lasagna2 import _balance_ingredients as bi
from lasagna2 import _balance_v2 as bv
from lasagna2 import core

CONTEXT = b'{"sampling":{"dt":1,"t0":"start"},"unit":"test"}'


def components(codec="raw"):
    requested = bc.RequestedPlan(
        6,
        (
            bc.RequestedSegment(bc.SegmentSpan(0, 1), "mean", 0.25),
            bc.RequestedSegment(bc.SegmentSpan(2, 4), "linear", 0.5),
            bc.RequestedSegment(bc.SegmentSpan(5, 5), "mean", 2.0),
        ),
        codec,
    )
    plan = bi.prepare_explicit_plan([0, 1, 10, 12, 14, 8], requested)
    blocks = tuple(
        bv.ResidualBlock(index, codec, payload)
        for index, payload in enumerate(bi.prepare_residual_payloads(plan))
    )
    return plan, blocks, CONTEXT


def native_bytes(codec=0):
    """Independent tiny wire fixture: no explicit-plan or accounting dependency."""
    values = ((-1, 1), (0, 0, 0))
    if codec == 0:
        payloads = tuple(struct.pack(f"<{len(v)}i", *v) for v in values)
    elif codec == 1:
        payloads = tuple(core.encode_int_list_varint(list(v)) for v in values)
    else:
        payloads = tuple(core.encode_int_list_zero_run_varint(list(v)) for v in values)
    table = struct.pack("<IIIfffff", 0, 1, 0, 4, 9, -0.0, 0.5, 3) + struct.pack(
        "<IIIfffff", 2, 4, 1, 10, 2, 8, 0.25, -0.0
    )
    artifact = (
        struct.pack("<4sHHIIIII", b"LSG2", 2, 0, len(CONTEXT), 5, 2, 0, 0)
        + CONTEXT
        + table
        + struct.pack("<IIII", codec, 0, 0, 0)
        + struct.pack("<III", 0, 2, len(payloads[0]))
        + payloads[0]
        + struct.pack("<III", 1, 3, len(payloads[1]))
        + payloads[1]
    )
    # Test reference offsets come from the frozen wire layout, not either module.
    table_start = 28 + len(CONTEXT)
    section = table_start + 2 * 32
    first_block = section + 16
    second_block = first_block + 12 + len(payloads[0])
    return artifact, (
        ("file_header", 0, 28, None),
        ("context", 28, table_start, None),
        ("segment", table_start, table_start + 32, 0),
        ("segment", table_start + 32, section, 1),
        ("residual_section_header", section, first_block, None),
        ("residual_block_header", first_block, first_block + 12, 0),
        ("residual_payload", first_block + 12, second_block, 0),
        ("residual_block_header", second_block, second_block + 12, 1),
        ("residual_payload", second_block + 12, len(artifact), 1),
    )


def patch(artifact, offset, fmt, value):
    data = bytearray(artifact)
    struct.pack_into(fmt, data, offset, value)
    return bytes(data)


def assert_immutable(value):
    if is_dataclass(value):
        assert value.__dataclass_params__.frozen
        assert not hasattr(value, "__dict__")
        for field in fields(value):
            child = getattr(value, field.name)
            with pytest.raises((FrozenInstanceError, AttributeError)):
                setattr(value, field.name, child)
            assert_immutable(child)
    elif type(value) is tuple:
        for child in value:
            assert_immutable(child)
    else:
        assert (
            value is None or type(value) in (str, bytes, int) or isinstance(value, Enum)
        )
    hash(value)


@pytest.mark.parametrize("codec", ("raw", "varint", "zero-run"))
def test_exact_component_cost_before_serialization_and_full_reconciliation(codec):
    plan, blocks, context = components(codec)
    before = copy.deepcopy((plan, blocks, context))
    cost = ba.measure_components(plan, blocks, context)
    assert cost.evidence.kind is bc.CostKind.EXACT_COMPONENT
    assert cost.evidence.scope == "artifact"
    assert cost.payload_bytes == tuple(len(b.payload.data) for b in blocks)
    assert cost.file_header_bytes == core.FILE_HEADER_STRUCT.size
    assert cost.context_bytes == len(context)
    assert cost.segment_table_bytes == 3 * core.SEGMENT_ENTRY_V2_STRUCT.size
    assert (
        cost.residual_section_header_bytes == core.RESIDUAL_SECTION_HEADER_STRUCT.size
    )
    assert (
        cost.residual_block_header_bytes == 3 * core.RESIDUAL_BLOCK_HEADER_STRUCT.size
    )
    assert cost.total_bytes == 44 + len(context) + 44 * 3 + sum(cost.payload_bytes)
    artifact = bv.assemble_v2(plan, blocks, context)
    reconciliation = ba.reconcile_cost(cost, artifact)
    ledger = reconciliation.ledger
    assert type(reconciliation) is ba.CostReconciliation
    assert reconciliation.components is cost
    assert ledger.evidence.kind is bc.CostKind.OBSERVED_ARTIFACT
    assert (
        cost.total_bytes
        == ledger.total_bytes
        == reconciliation.artifact_length
        == len(artifact)
    )
    assert cost.structural_bytes == ledger.structural_bytes
    assert sum(cost.payload_bytes) == ledger.payload_bytes
    assert ledger.structural_bytes + ledger.payload_bytes == len(artifact)
    assert ledger.evidence.byte_count == len(artifact)
    assert (plan, blocks, context) == before
    assert ba.reconcile_cost(cost, artifact) == reconciliation
    assert_immutable(cost)
    assert_immutable(ledger)
    assert_immutable(reconciliation)


def test_component_cost_does_not_materialize_or_inspect_an_artifact(monkeypatch):
    args = components()

    def forbidden(*args, **kwargs):
        pytest.fail(
            "component accounting attempted complete serialization or observation"
        )

    monkeypatch.setattr(bv, "assemble_v2", forbidden)
    monkeypatch.setattr(ba, "inspect_v2", forbidden)
    monkeypatch.setattr(core, "encode_timeseries_v2", forbidden)
    monkeypatch.setattr(core, "decode_timeseries", forbidden)
    cost = ba.measure_components(*args)
    assert cost.evidence.kind is bc.CostKind.EXACT_COMPONENT
    assert cost.total_bytes > sum(cost.payload_bytes)


@pytest.mark.parametrize("codec", (0, 1, 2))
def test_inspector_derives_exact_half_open_contiguous_ledger_from_bytes(codec):
    artifact, expected = native_bytes(codec)
    ledger = ba.inspect_v2(artifact)
    actual = tuple((i.kind, i.start, i.end, i.segment_id) for i in ledger.intervals)
    assert actual == expected
    assert ledger.intervals[0].start == 0
    assert ledger.intervals[-1].end == len(artifact)
    assert all(a.end == b.start for a, b in zip(ledger.intervals, ledger.intervals[1:]))
    assert all(i.start < i.end for i in ledger.intervals)
    assert sum(i.byte_count for i in ledger.intervals) == len(artifact)
    assert b"".join(artifact[i.start : i.end] for i in ledger.intervals) == artifact
    assert ledger == ba.inspect_v2(bytes(bytearray(artifact)))
    assert ledger.structural_bytes + ledger.payload_bytes == len(artifact)


def test_inspector_uses_no_plan_accountant_assembler_or_residual_decoder(monkeypatch):
    artifact, _expected = native_bytes(2)

    def forbidden(*args, **kwargs):
        pytest.fail(
            "inspector relied on a plan, component computation or numerical decoder"
        )

    # _layout is a ledger invariant check, not an offset source. Track its
    # arguments separately while leaving the byte walk independent.
    original_layout = ba._layout
    calls = []

    def layout(context_bytes, payload_bytes):
        calls.append((context_bytes, payload_bytes))
        return original_layout(context_bytes, payload_bytes)

    monkeypatch.setattr(ba, "_layout", layout)
    for module, names in (
        (bv, ("assemble_v2", "validate_components")),
        (ba, ("measure_components", "validate_components")),
        (bi, ("prepare_explicit_plan", "prepare_residual_payloads")),
        (
            core,
            (
                "decode_timeseries",
                "decode_int_list_varint",
                "decode_int_list_zero_run_varint",
            ),
        ),
    ):
        for name in names:
            monkeypatch.setattr(module, name, forbidden)
    ledger = ba.inspect_v2(artifact)
    assert ledger.total_bytes == len(artifact)
    assert calls == [(len(CONTEXT), (2, 2))]


def test_structural_inspection_is_not_payload_or_fidelity_certification():
    artifact, intervals = native_bytes(1)
    payload_start = intervals[6][1]
    invalid_payload = patch(artifact, payload_start, "<B", 0x80)
    invalid_payload = patch(invalid_payload, payload_start + 1, "<B", 0x80)
    assert ba.inspect_v2(invalid_payload).total_bytes == len(artifact)
    with pytest.raises(ValueError, match="Truncated varint"):
        core.decode_timeseries(invalid_payload)


def test_reserved_fields_keep_read_and_ignore_semantics_without_reinterpretation():
    artifact, intervals = native_bytes()
    changed = patch(artifact, 6, "<H", 65535)
    changed = patch(changed, 20, "<I", 2**32 - 1)
    changed = patch(changed, 24, "<I", 42)
    for offset in (4, 8, 12):
        changed = patch(changed, intervals[4][1] + offset, "<I", 2**32 - 1)
    assert ba.inspect_v2(changed) == ba.inspect_v2(artifact)
    assert core.decode_timeseries(changed) == core.decode_timeseries(artifact)


@pytest.mark.parametrize("codec", (0, 1, 2))
def test_every_truncation_of_header_context_table_section_block_and_payload_is_rejected(
    codec,
):
    artifact, _intervals = native_bytes(codec)
    for cut in range(len(artifact)):
        with pytest.raises(bc.ContractError):
            ba.inspect_v2(artifact[:cut])


@pytest.mark.parametrize(
    "offset,fmt,value,code",
    (
        (0, "<4s", b"BAD!", "magic"),
        (4, "<H", 1, "version"),
        (4, "<H", 3, "version"),
        (4, "<H", 65535, "version"),
        (8, "<I", 0, "integer_range"),
        (8, "<I", core.MAX_CONTEXT_BYTES + 1, "integer_range"),
        (8, "<I", 2**32 - 1, "integer_range"),
        (12, "<I", 0, "integer_range"),
        (12, "<I", core.MAX_POINTS + 1, "integer_range"),
        (16, "<I", 0, "integer_range"),
        (16, "<I", core.MAX_SEGMENTS + 1, "integer_range"),
        (16, "<I", 6, "integer_range"),
    ),
)
def test_malformed_header_fields_and_declared_lengths(offset, fmt, value, code):
    artifact, _intervals = native_bytes()
    with pytest.raises(bc.ContractError, match=code):
        ba.inspect_v2(patch(artifact, offset, fmt, value))


@pytest.mark.parametrize(
    "field_offset,fmt,value,code",
    (
        (0, "<I", 1, "segment_coverage"),
        (4, "<I", 5, "segment_coverage"),
        (8, "<I", 3, "predictor"),
        (12, "<f", float("nan"), "metadata"),
        (16, "<f", float("inf"), "metadata"),
        (20, "<f", -float("inf"), "metadata"),
        (24, "<f", 0, "metadata"),
        (24, "<f", -1, "metadata"),
        (28, "<f", float("nan"), "metadata"),
    ),
)
def test_malformed_segment_fields(field_offset, fmt, value, code):
    artifact, intervals = native_bytes()
    with pytest.raises(bc.ContractError, match=code):
        ba.inspect_v2(patch(artifact, intervals[2][1] + field_offset, fmt, value))


@pytest.mark.parametrize("field_offset,value", ((0, 1), (0, 3), (4, 2), (4, 3)))
def test_overlapping_incomplete_and_inverted_segment_coverage(field_offset, value):
    artifact, intervals = native_bytes()
    with pytest.raises(bc.ContractError, match="segment_coverage"):
        ba.inspect_v2(patch(artifact, intervals[3][1] + field_offset, "<I", value))


@pytest.mark.parametrize("codec", (0, 1, 2))
@pytest.mark.parametrize(
    "block,field_offset,value,code",
    (
        (0, 0, 1, "block_order"),
        (1, 0, 0, "block_order"),
        (1, 0, 2**32 - 1, "block_order"),
        (0, 4, 0, "residual_count"),
        (1, 4, 2, "residual_count"),
        (0, 8, 0, "integer_range"),
        (0, 8, core.MAX_RESIDUAL_BLOCK_BYTES + 1, "integer_range"),
        (0, 8, 2**32 - 1, "integer_range"),
    ),
)
def test_malformed_block_identifiers_counts_and_payload_lengths(
    codec, block, field_offset, value, code
):
    artifact, intervals = native_bytes(codec)
    offset = intervals[5 if block == 0 else 7][1]
    with pytest.raises(bc.ContractError, match=code):
        ba.inspect_v2(patch(artifact, offset + field_offset, "<I", value))


def test_incorrect_raw_payload_length_and_unsupported_global_codec():
    artifact, intervals = native_bytes()
    with pytest.raises(bc.ContractError, match="payload_length"):
        ba.inspect_v2(patch(artifact, intervals[5][1] + 8, "<I", 7))
    with pytest.raises(bc.ContractError, match="codec"):
        ba.inspect_v2(patch(artifact, intervals[4][1], "<I", 3))


@pytest.mark.parametrize("codec", (1, 2))
def test_declared_payload_larger_than_remaining_bytes_is_rejected(codec):
    artifact, intervals = native_bytes(codec)
    changed = patch(artifact, intervals[7][1] + 8, "<I", core.MAX_RESIDUAL_BLOCK_BYTES)
    with pytest.raises(bc.ContractError, match="truncated"):
        ba.inspect_v2(changed)


@pytest.mark.parametrize("codec", (0, 1, 2))
def test_missing_or_extra_blocks_and_unexpected_trailing_bytes_are_rejected(codec):
    artifact, intervals = native_bytes(codec)
    for bad in (
        artifact[: intervals[7][1]],
        artifact + artifact[intervals[7][1] :],
        artifact + b"\0",
    ):
        with pytest.raises(bc.ContractError):
            ba.inspect_v2(bad)


def test_inspector_checks_declared_table_bound_before_reading_any_segment(monkeypatch):
    artifact, _intervals = native_bytes()
    artifact = patch(artifact, 12, "<I", core.MAX_POINTS)
    artifact = patch(artifact, 16, "<I", core.MAX_SEGMENTS)

    class ForbiddenStruct:
        size = core.SEGMENT_ENTRY_V2_STRUCT.size

        def unpack_from(self, *args):
            pytest.fail("declared table was read before bounds checking")

    monkeypatch.setattr(core, "SEGMENT_ENTRY_V2_STRUCT", ForbiddenStruct())
    with pytest.raises(bc.ContractError, match="truncated"):
        ba.inspect_v2(artifact)


@pytest.mark.parametrize(
    "limit",
    (
        "MAX_POINTS",
        "MAX_SEGMENTS",
        "MAX_SEGMENT_POINTS",
        "MAX_CONTEXT_BYTES",
        "MAX_RESIDUAL_BLOCK_BYTES",
        "MAX_INPUT_BYTES",
    ),
)
def test_inspector_reuses_existing_structural_limits(monkeypatch, limit):
    artifact, _intervals = native_bytes()
    monkeypatch.setattr(core, limit, 1)
    with pytest.raises(bc.ContractError):
        ba.inspect_v2(artifact)


def test_invalid_context_cannot_yield_a_structural_ledger():
    artifact, _intervals = native_bytes()
    changed = artifact[:28] + b"\xff" + artifact[29:]
    with pytest.raises(bc.ContractError, match="context_representation"):
        ba.inspect_v2(changed)


@pytest.mark.parametrize("artifact", (bytearray(b"x"), memoryview(b"x"), None, "LSG2"))
def test_inspector_requires_immutable_bytes(artifact):
    with pytest.raises(bc.ContractError, match="bytes_type"):
        ba.inspect_v2(artifact)


def test_reconciliation_rejects_complete_cost_mismatch_and_same_total_component_mismatch():
    args = components()
    cost = ba.measure_components(*args)
    artifact = bv.assemble_v2(*args)
    for bad in (
        replace(cost, context_bytes=cost.context_bytes + 1),
        replace(
            cost,
            context_bytes=cost.context_bytes + 1,
            payload_bytes=(cost.payload_bytes[0] - 1, *cost.payload_bytes[1:]),
        ),
    ):
        with pytest.raises(bc.ContractError, match="cost_mismatch"):
            ba.reconcile_cost(bad, artifact)
    assert ba.reconcile_cost(cost, artifact).artifact_length == len(artifact)


@pytest.mark.parametrize("kind", tuple(bc.CostKind))
def test_generic_estimated_exact_or_observed_counts_cannot_replace_component_ledger(
    kind,
):
    args = components()
    artifact = bv.assemble_v2(*args)
    with pytest.raises(bc.ContractError, match="record_type"):
        ba.reconcile_cost(bc.CostEvidence(kind, len(artifact), "artifact"), artifact)


def test_reconciliation_always_inspects_actual_bytes_and_does_not_certify(monkeypatch):
    args = components()
    cost = ba.measure_components(*args)
    artifact = bv.assemble_v2(*args)
    inspect = ba.inspect_v2
    calls = []

    def tracked(data):
        calls.append(data)
        return inspect(data)

    def forbidden(*args, **kwargs):
        pytest.fail("cost reconciliation attempted complete artifact certification")

    monkeypatch.setattr(ba, "inspect_v2", tracked)
    monkeypatch.setattr(bc, "VerifiedArtifact", forbidden)
    monkeypatch.setattr(bc, "VerificationEvidence", forbidden)
    monkeypatch.setattr(core, "decode_timeseries", forbidden)
    result = ba.reconcile_cost(cost, artifact)
    assert calls == [artifact]
    assert result.ledger.evidence.kind is bc.CostKind.OBSERVED_ARTIFACT
    corrupt = patch(artifact, 4, "<H", 3)  # Same length cannot hide invalid bytes.
    with pytest.raises(bc.ContractError, match="version"):
        ba.reconcile_cost(cost, corrupt)


def test_diagnostics_are_deterministic_for_malformed_artifact():
    artifact, intervals = native_bytes()
    corrupt = patch(artifact, intervals[7][1], "<I", 0)
    diagnostics = []
    for _ in range(2):
        with pytest.raises(bc.ContractError) as caught:
            ba.inspect_v2(corrupt)
        diagnostics.append((str(caught.value), caught.value.violations))
    assert diagnostics[0] == diagnostics[1]
    assert diagnostics[0][1] == (
        bc.ConstraintViolation("block_order", "blocks[1]", "expected segment_id 1"),
    )


def test_ledger_constructors_reject_gaps_overlaps_wrong_end_and_component_identities():
    artifact, _intervals = native_bytes()
    ledger = ba.inspect_v2(artifact)
    for intervals in (
        (replace(ledger.intervals[0], start=1), *ledger.intervals[1:]),
        (replace(ledger.intervals[0], end=29), *ledger.intervals[1:]),
        (*ledger.intervals[:-1], replace(ledger.intervals[-1], end=len(artifact) - 1)),
        (*ledger.intervals[:-1], replace(ledger.intervals[-1], segment_id=0)),
        ledger.intervals[::-1],
        list(ledger.intervals),
    ):
        with pytest.raises(bc.ContractError):
            ba.ArtifactLedger(intervals, len(artifact))


@pytest.mark.parametrize(
    "context,payloads",
    (
        (0, (1,)),
        (1, ()),
        (1, [1]),
        (1, (0,)),
        (1, (True,)),
        (1, (core.MAX_RESIDUAL_BLOCK_BYTES + 1,)),
    ),
)
def test_component_cost_records_are_immutable_bounded_complete_shapes(
    context, payloads
):
    with pytest.raises(bc.ContractError):
        ba.ComponentCost(context, payloads)


def test_component_measurement_rejects_invalid_payloads_instead_of_costing_them():
    plan, blocks, context = components("varint")
    bad = replace(
        blocks[0],
        payload=replace(blocks[0].payload, data=blocks[0].payload.data + b"\0"),
    )
    with pytest.raises(bc.ContractError, match="invalid_payload"):
        ba.measure_components(plan, (bad, *blocks[1:]), context)


@pytest.mark.parametrize("codec", ("raw", "varint", "zero-run"))
def test_singleton_unicode_context_reconciles_every_byte(codec):
    requested = bc.RequestedPlan(
        1, (bc.RequestedSegment(bc.SegmentSpan(0, 0), "mean", 2**-149),), codec
    )
    plan = bi.prepare_explicit_plan([0], requested)
    blocks = (bv.ResidualBlock(0, codec, bi.prepare_residual_payloads(plan)[0]),)
    context = '{"sampling":{"dt":0.125,"t0":"Ω"},"unit":"µm/秒"}'.encode()
    cost = ba.measure_components(plan, blocks, context)
    artifact = bv.assemble_v2(plan, blocks, context)
    result = ba.reconcile_cost(cost, artifact)
    assert cost.context_bytes == len(context)
    assert len(result.ledger.intervals) == 6
    assert cost.total_bytes == 44 + len(context) + 44 + len(blocks[0].payload.data)
    assert cost.total_bytes == result.ledger.total_bytes == len(artifact)
