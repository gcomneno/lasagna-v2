"""Private M002-E exact components, independent V2 byte ledger and reconciliation.

Components are measured before complete serialization. The inspector walks only
artifact bytes and wire structs; it does not decode residuals or certify fidelity.
Reconciliation is complete-byte evidence, never complete-artifact acceptance.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass

from . import _balance_contracts as bc
from . import core
from ._balance_v2 import ResidualBlock, validate_components, validate_context


@dataclass(frozen=True, slots=True)
class ComponentCost:
    """Exact native V2 sizes using actual payloads, with no artifact allocated."""

    context_bytes: int
    payload_bytes: tuple[int, ...]

    def __post_init__(self) -> None:
        bc._integer(self.context_bytes, "components.context", 1, core.MAX_CONTEXT_BYTES)
        bc._tuple(self.payload_bytes, "components.payloads")
        bc._integer(
            len(self.payload_bytes), "components.segment_count", 1, core.MAX_SEGMENTS
        )
        for index, length in enumerate(self.payload_bytes):
            bc._integer(
                length,
                f"components.payloads[{index}]",
                1,
                min(core.MAX_RESIDUAL_BLOCK_BYTES, core.UINT32_MAX),
            )
        bc._integer(self.total_bytes, "components.total", 1, core.MAX_INPUT_BYTES)

    @property
    def file_header_bytes(self) -> int:
        return core.FILE_HEADER_STRUCT.size

    @property
    def segment_table_bytes(self) -> int:
        return len(self.payload_bytes) * core.SEGMENT_ENTRY_V2_STRUCT.size

    @property
    def residual_section_header_bytes(self) -> int:
        return core.RESIDUAL_SECTION_HEADER_STRUCT.size

    @property
    def residual_block_header_bytes(self) -> int:
        return len(self.payload_bytes) * core.RESIDUAL_BLOCK_HEADER_STRUCT.size

    @property
    def structural_bytes(self) -> int:
        return (
            self.file_header_bytes
            + self.context_bytes
            + self.segment_table_bytes
            + self.residual_section_header_bytes
            + self.residual_block_header_bytes
        )

    @property
    def total_bytes(self) -> int:
        return self.structural_bytes + sum(self.payload_bytes)

    @property
    def evidence(self) -> bc.CostEvidence:
        return bc.CostEvidence(
            bc.CostKind.EXACT_COMPONENT, self.total_bytes, "artifact"
        )


def measure_components(
    plan: bc.ExplicitPlan, blocks: tuple[ResidualBlock, ...], context: bytes
) -> ComponentCost:
    """Validate supplied components and count bytes without assembling a stream."""
    validate_components(plan, blocks, context)
    return ComponentCost(
        len(context), tuple(len(block.payload.data) for block in blocks)
    )


@dataclass(frozen=True, slots=True)
class ByteInterval:
    """Half-open byte interval; segment_id is absent for global components."""

    kind: str
    start: int
    end: int
    segment_id: int | None = None

    def __post_init__(self) -> None:
        bc._choice(
            self.kind,
            "interval.kind",
            (
                "file_header",
                "context",
                "segment",
                "residual_section_header",
                "residual_block_header",
                "residual_payload",
            ),
        )
        bc._integer(self.start, "interval.start", 0, core.MAX_INPUT_BYTES)
        bc._integer(self.end, "interval.end", self.start + 1, core.MAX_INPUT_BYTES)
        if self.kind in ("segment", "residual_block_header", "residual_payload"):
            bc._integer(
                self.segment_id, "interval.segment_id", 0, core.MAX_SEGMENTS - 1
            )
        elif self.segment_id is not None:
            raise bc.ContractError(
                "interval_identity", "interval", "global component has no segment_id"
            )

    @property
    def byte_count(self) -> int:
        return self.end - self.start


def _layout(context_bytes: int, payload_bytes: tuple[int, ...]) -> tuple[tuple, ...]:
    """Expected component identities/sizes; never used to parse artifact offsets."""
    return (
        ("file_header", None, core.FILE_HEADER_STRUCT.size),
        ("context", None, context_bytes),
        *(
            ("segment", index, core.SEGMENT_ENTRY_V2_STRUCT.size)
            for index in range(len(payload_bytes))
        ),
        ("residual_section_header", None, core.RESIDUAL_SECTION_HEADER_STRUCT.size),
        *(
            entry
            for index, length in enumerate(payload_bytes)
            for entry in (
                (
                    "residual_block_header",
                    index,
                    core.RESIDUAL_BLOCK_HEADER_STRUCT.size,
                ),
                ("residual_payload", index, length),
            )
        ),
    )


@dataclass(frozen=True, slots=True)
class ArtifactLedger:
    """Immutable contiguous complete-byte ledger; structural evidence only."""

    intervals: tuple[ByteInterval, ...]
    total_bytes: int

    def __post_init__(self) -> None:
        bc._tuple(self.intervals, "ledger.intervals")
        bc._integer(self.total_bytes, "ledger.total", 1, core.MAX_INPUT_BYTES)
        offset = 0
        for interval in self.intervals:
            bc._record(interval, ByteInterval, "ledger.interval")
            interval.__post_init__()
            if interval.start != offset:
                raise bc.ContractError(
                    "ledger_contiguity", "ledger", f"expected start {offset}"
                )
            offset = interval.end
        if offset != self.total_bytes:
            raise bc.ContractError(
                "ledger_consumption",
                "ledger",
                "final offset must equal artifact length",
            )
        context = tuple(i.byte_count for i in self.intervals if i.kind == "context")
        payloads = tuple(
            i.byte_count for i in self.intervals if i.kind == "residual_payload"
        )
        if len(context) != 1 or not 1 <= len(payloads) <= core.MAX_SEGMENTS:
            raise bc.ContractError(
                "ledger_layout", "ledger", "expected native nonempty V2 layout"
            )
        observed = tuple((i.kind, i.segment_id, i.byte_count) for i in self.intervals)
        if observed != _layout(context[0], payloads):
            raise bc.ContractError(
                "ledger_layout", "ledger", "expected ordered native V2 components"
            )

    @property
    def payload_bytes(self) -> int:
        return sum(i.byte_count for i in self.intervals if i.kind == "residual_payload")

    @property
    def structural_bytes(self) -> int:
        return sum(i.byte_count for i in self.intervals if i.kind != "residual_payload")

    @property
    def evidence(self) -> bc.CostEvidence:
        return bc.CostEvidence(
            bc.CostKind.OBSERVED_ARTIFACT, self.total_bytes, "artifact"
        )


def inspect_v2(artifact: bytes) -> ArtifactLedger:
    """Walk bounded native V2 bytes independently of plans/component accounting.

    Reserved fields retain read-and-ignore semantics. Ordering is deliberately
    stricter than the legacy decoder. Compressed payload content/fidelity is not
    certified: only framing, lengths and complete byte consumption are inspected.
    """
    bc._bytes(artifact, "artifact", core.MAX_INPUT_BYTES)
    intervals = []
    offset = 0

    def take(kind: str, length: int, segment_id: int | None = None) -> int:
        nonlocal offset
        # Compare remaining bytes before slicing, unpacking or count-driven work.
        if length > len(artifact) - offset:
            raise bc.ContractError(
                "truncated", kind, f"need {length} bytes at offset {offset}"
            )
        start = offset
        offset += length
        intervals.append(ByteInterval(kind, start, offset, segment_id))
        return start

    header = take("file_header", core.FILE_HEADER_STRUCT.size)
    magic, version, _flags, context_length, count, segments, _r1, _r2 = (
        core.FILE_HEADER_STRUCT.unpack_from(artifact, header)
    )
    if magic != b"LSG2":
        raise bc.ContractError("magic", "file_header", "expected LSG2 magic")
    if version != core.FORMAT_VERSION_V2:
        raise bc.ContractError(
            "version", "file_header", "expected native V2 format identifier"
        )
    bc._integer(context_length, "file_header.context_length", 1, core.MAX_CONTEXT_BYTES)
    bc._integer(count, "file_header.sample_count", 1, core.MAX_POINTS)
    bc._integer(segments, "file_header.segment_count", 1, min(core.MAX_SEGMENTS, count))
    context_start = take("context", context_length)
    validate_context(artifact[context_start:offset])
    # Check the whole table before allocating per-segment records or looping.
    if segments * core.SEGMENT_ENTRY_V2_STRUCT.size > len(artifact) - offset:
        raise bc.ContractError(
            "truncated", "segment_table", "declared table exceeds remaining bytes"
        )
    lengths = []
    expected_start = 0
    for index in range(segments):
        start = take("segment", core.SEGMENT_ENTRY_V2_STRUCT.size, index)
        first, last, predictor, mean, slope, intercept, step, seed = (
            core.SEGMENT_ENTRY_V2_STRUCT.unpack_from(artifact, start)
        )
        if first != expected_start or last < first or last >= count:
            raise bc.ContractError(
                "segment_coverage",
                f"segments[{index}]",
                "expected ordered complete coverage",
            )
        if predictor not in (0, 1, 2):
            raise bc.ContractError(
                "predictor", f"segments[{index}]", "unsupported V2 predictor"
            )
        if (
            not all(math.isfinite(v) for v in (mean, slope, intercept, step, seed))
            or step <= 0
        ):
            raise bc.ContractError(
                "metadata",
                f"segments[{index}]",
                "expected finite metadata and positive Q",
            )
        length = last - first + 1
        bc._integer(length, f"segments[{index}].length", 1, core.MAX_SEGMENT_POINTS)
        lengths.append(length)
        expected_start = last + 1
    if expected_start != count:
        raise bc.ContractError(
            "segment_coverage", "segments", "table must cover declared samples"
        )
    section = take("residual_section_header", core.RESIDUAL_SECTION_HEADER_STRUCT.size)
    codec, _r1, _r2, _r3 = core.RESIDUAL_SECTION_HEADER_STRUCT.unpack_from(
        artifact, section
    )
    if codec not in (
        core.RESIDUAL_CODEC_RAW_INT32,
        core.RESIDUAL_CODEC_VARINT,
        core.RESIDUAL_CODEC_ZERO_RUN_VARINT,
    ):
        raise bc.ContractError(
            "codec", "residual_section_header", "unsupported global V2 codec"
        )
    for index in range(segments):
        start = take(
            "residual_block_header", core.RESIDUAL_BLOCK_HEADER_STRUCT.size, index
        )
        segment_id, residual_count, byte_length = (
            core.RESIDUAL_BLOCK_HEADER_STRUCT.unpack_from(artifact, start)
        )
        if segment_id != index:
            raise bc.ContractError(
                "block_order", f"blocks[{index}]", f"expected segment_id {index}"
            )
        if residual_count != lengths[index]:
            raise bc.ContractError(
                "residual_count", f"blocks[{index}]", "must match segment sample count"
            )
        bc._integer(
            byte_length,
            f"blocks[{index}].byte_length",
            1,
            core.MAX_RESIDUAL_BLOCK_BYTES,
        )
        if (
            codec == core.RESIDUAL_CODEC_RAW_INT32
            and byte_length != residual_count * struct.calcsize("<i")
        ):
            raise bc.ContractError(
                "payload_length",
                f"blocks[{index}]",
                "expected one raw int32 per sample",
            )
        take("residual_payload", byte_length, index)
    if offset != len(artifact):
        raise bc.ContractError(
            "trailing_bytes", "artifact", f"unexpected bytes at offset {offset}"
        )
    return ArtifactLedger(tuple(intervals), len(artifact))


@dataclass(frozen=True, slots=True)
class CostReconciliation:
    """Exact equality of component sizes, observed intervals and actual length."""

    components: ComponentCost
    ledger: ArtifactLedger
    artifact_length: int

    def __post_init__(self) -> None:
        bc._record(self.components, ComponentCost, "reconciliation.components")
        bc._record(self.ledger, ArtifactLedger, "reconciliation.ledger")
        self.components.__post_init__()
        self.ledger.__post_init__()
        bc._integer(
            self.artifact_length, "reconciliation.length", 1, core.MAX_INPUT_BYTES
        )
        observed = tuple(
            (i.kind, i.segment_id, i.byte_count) for i in self.ledger.intervals
        )
        if (
            self.components.total_bytes != self.artifact_length
            or self.ledger.total_bytes != self.artifact_length
            or observed
            != _layout(self.components.context_bytes, self.components.payload_bytes)
        ):
            raise bc.ContractError(
                "cost_mismatch",
                "reconciliation",
                "component, observed and actual bytes must match exactly",
            )


def reconcile_cost(components: ComponentCost, artifact: bytes) -> CostReconciliation:
    """Inspect bytes afresh; never trust a supplied/stale ledger or a size estimate."""
    bc._record(components, ComponentCost, "components")
    return CostReconciliation(components, inspect_v2(artifact), len(artifact))
