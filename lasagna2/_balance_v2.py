"""Private M002-E explicit V2 serialization boundary, without numerical choices.

Only represented metadata and already encoded blocks are emitted. Source-to-wire
and source-to-residual correspondence remain Specification responsibilities.
Canonical coding checks do not repair or replace the supplied payload bytes.
No complete-artifact verification or acceptance is performed here.
"""

from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass

from . import _balance_contracts as bc
from . import _balance_ingredients as bi
from . import core


def _wire_integer(value: int, path: str, minimum: int, maximum: int) -> None:
    bc._integer(value, path, minimum, min(maximum, core.UINT32_MAX))


@dataclass(frozen=True, slots=True)
class ResidualBlock:
    """Identity envelope for a prepared payload, excluding all wire framing.

    codec labels the encoding actually supplied; it is not a per-block choice.
    Every block must match the plan's single global codec and ordered position.
    """

    segment_id: int
    codec: bc.CodecId
    payload: bc.EncodedResidualPayload

    def __post_init__(self) -> None:
        _wire_integer(self.segment_id, "block.segment_id", 0, core.MAX_SEGMENTS - 1)
        bc._choice(self.codec, "block.codec", ("raw", "varint", "zero-run"))
        bc._record(self.payload, bc.EncodedResidualPayload, "block.payload")
        self.payload.__post_init__()
        _wire_integer(
            self.payload.residual_count,
            "block.residual_count",
            1,
            core.MAX_SEGMENT_POINTS,
        )
        _wire_integer(
            len(self.payload.data),
            "block.byte_length",
            1,
            core.MAX_RESIDUAL_BLOCK_BYTES,
        )


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result: dict = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate context key")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise ValueError("nonfinite JSON constant")


def _finite_json_float(value: str) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("nonfinite JSON number")
    return result


def validate_context(context: bytes) -> None:
    """Validate explicit UTF-8 JSON bytes without normalizing their spelling.

    Require the metadata carried by the private input contract. Extra JSON
    members are retained byte-for-byte; duplicate keys/nonfinite JSON are refused.
    """
    bc._bytes(context, "context", core.MAX_CONTEXT_BYTES)
    _wire_integer(len(context), "context.byte_length", 1, core.MAX_CONTEXT_BYTES)
    try:
        core._validate_context_bytes(context)  # Size/depth before JSON allocation.
        value = json.loads(
            context.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_invalid_constant,
            parse_float=_finite_json_float,
        )
    except (ValueError, RecursionError) as exc:
        raise bc.ContractError(
            "context_representation", "context", "expected bounded UTF-8 JSON"
        ) from exc
    if type(value) is not dict or type(value.get("sampling")) is not dict:
        raise bc.ContractError(
            "context_shape", "context", "expected an object with a sampling object"
        )
    bc._real(value["sampling"].get("dt"), "context.sampling.dt", positive=True)
    for path, text in (
        ("context.sampling.t0", value["sampling"].get("t0")),
        ("context.unit", value.get("unit")),
    ):
        bc._text(text, path)
        try:
            text.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise bc.ContractError(
                "context_encoding", path, "expected UTF-8 text"
            ) from exc


def _canonical_binary32(value: float, path: str, *, positive: bool = False) -> None:
    bc._real(value, path, positive=positive)
    try:
        represented = struct.unpack("<f", struct.pack("<f", value))[0]
    except (OverflowError, struct.error) as exc:
        raise bc.ContractError(
            "binary32", path, "expected an already represented finite binary32 value"
        ) from exc
    if represented != value or math.copysign(1, represented) != math.copysign(1, value):
        raise bc.ContractError(
            "binary32", path, "expected an already represented finite binary32 value"
        )


def _validate_plan(plan: bc.ExplicitPlan) -> None:
    # Recheck nested records at this boundary, including wire ranges. No rounding,
    # fitting, predictions, quantization or source-dependent checks are invoked.
    bc._record(plan, bc.ExplicitPlan, "plan")
    bc._record(plan.requested, bc.RequestedPlan, "plan.requested")
    bc._tuple(plan.requested.segments, "plan.requested.segments")
    _wire_integer(plan.sample_count, "plan.sample_count", 1, core.MAX_POINTS)
    _wire_integer(
        len(plan.requested.segments), "plan.segment_count", 1, core.MAX_SEGMENTS
    )
    for index, requested in enumerate(plan.requested.segments):
        path = f"plan.requested.segments[{index}]"
        bc._record(requested, bc.RequestedSegment, path)
        bc._record(requested.span, bc.SegmentSpan, f"{path}.span")
        requested.span.__post_init__()
        _wire_integer(requested.span.start_idx, f"{path}.start", 0, core.MAX_POINTS - 1)
        _wire_integer(requested.span.end_idx, f"{path}.end", 0, core.MAX_POINTS - 1)
        _wire_integer(
            requested.span.sample_count, f"{path}.length", 1, core.MAX_SEGMENT_POINTS
        )
        requested.__post_init__()
    plan.requested.__post_init__()
    plan.__post_init__()
    for index, segment in enumerate(plan.segments):
        path = f"plan.segments[{index}]"
        segment.__post_init__()
        segment.source.__post_init__()
        segment.represented.__post_init__()
        for name in ("mean", "slope", "intercept", "seed"):
            _canonical_binary32(
                getattr(segment.represented, name), f"{path}.represented.{name}"
            )
        _canonical_binary32(
            segment.represented_q, f"{path}.represented_q", positive=True
        )


def validate_components(
    plan: bc.ExplicitPlan, blocks: tuple[ResidualBlock, ...], context: bytes
) -> None:
    """Check serialization inputs and exact canonical residual correspondence.

    Positional payload records alone cannot attest codec/segment identities;
    callers explicitly envelope preparation outputs in ResidualBlock records.
    """
    _validate_plan(plan)
    validate_context(context)
    bc._tuple(blocks, "blocks")
    if len(blocks) != len(plan.segments):
        raise bc.ContractError(
            "payload_count", "blocks", "expected one block per segment"
        )
    total = (
        core.FILE_HEADER_STRUCT.size
        + len(context)
        + len(plan.segments) * core.SEGMENT_ENTRY_V2_STRUCT.size
        + core.RESIDUAL_SECTION_HEADER_STRUCT.size
        + len(blocks) * core.RESIDUAL_BLOCK_HEADER_STRUCT.size
    )
    # Validate all sizes before decoding any payload or allocating an artifact.
    for index, (block, segment) in enumerate(zip(blocks, plan.segments)):
        path = f"blocks[{index}]"
        bc._record(block, ResidualBlock, path)
        block.__post_init__()
        if block.segment_id != index:
            raise bc.ContractError("block_order", path, f"expected segment_id {index}")
        if block.codec != plan.codec:
            raise bc.ContractError(
                "codec_identity", path, "must match the global plan codec"
            )
        if block.payload.residual_count != len(segment.residuals):
            raise bc.ContractError(
                "residual_count", path, "must match the segment sample count"
            )
        total += len(block.payload.data)
    bc._integer(total, "artifact.byte_count", 1, core.MAX_INPUT_BYTES)
    coder = {
        "raw": bi.RawCoding,
        "varint": bi.VarintCoding,
        "zero-run": bi.ZeroRunCoding,
    }[plan.codec]()
    for index, (block, segment) in enumerate(zip(blocks, plan.segments)):
        path = f"blocks[{index}].payload"
        try:
            # Each call starts a fresh cursor/run. The adapter also checks
            # canonical re-encoding, including complete byte consumption.
            decoded = coder.decode(block.payload)
        except ValueError as exc:
            raise bc.ContractError(
                "invalid_payload", path, "expected a complete canonical int32 payload"
            ) from exc
        if decoded != segment.residuals:
            raise bc.ContractError(
                "residual_values", path, "decoded values differ from plan residuals"
            )


def assemble_v2(
    plan: bc.ExplicitPlan, blocks: tuple[ResidualBlock, ...], context: bytes
) -> bytes:
    """Serialize precisely the explicit represented plan into native V2 bytes."""
    validate_components(plan, blocks, context)
    result = bytearray(
        core.FILE_HEADER_STRUCT.pack(
            b"LSG2",
            core.FORMAT_VERSION_V2,
            0,
            len(context),
            plan.sample_count,
            len(plan.segments),
            0,
            0,
        )
    )
    result.extend(context)
    for segment in plan.segments:
        decision, parameters = segment.requested, segment.represented
        result.extend(
            core.SEGMENT_ENTRY_V2_STRUCT.pack(
                decision.span.start_idx,
                decision.span.end_idx,
                0 if decision.predictor == "mean" else 1,
                parameters.mean,
                parameters.slope,
                parameters.intercept,
                segment.represented_q,
                parameters.seed,
            )
        )
    codec = {
        "raw": core.RESIDUAL_CODEC_RAW_INT32,
        "varint": core.RESIDUAL_CODEC_VARINT,
        "zero-run": core.RESIDUAL_CODEC_ZERO_RUN_VARINT,
    }[plan.codec]
    result.extend(core.RESIDUAL_SECTION_HEADER_STRUCT.pack(codec, 0, 0, 0))
    for block in blocks:
        result.extend(
            core.RESIDUAL_BLOCK_HEADER_STRUCT.pack(
                block.segment_id,
                block.payload.residual_count,
                len(block.payload.data),
            )
        )
        result.extend(block.payload.data)
    return bytes(result)
