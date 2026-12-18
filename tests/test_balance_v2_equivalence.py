"""Consolidated legacy 36 cases plus corresponding adaptive V2 decisions."""

import pytest

from lasagna2 import _balance_accounting as ba
from lasagna2 import _balance_contracts as bc
from lasagna2 import _balance_ingredients as bi
from lasagna2 import _balance_policy as bp
from lasagna2 import _balance_verification as v
from lasagna2 import core


@pytest.mark.parametrize("mode", ("fixed", "adaptive"))
@pytest.mark.parametrize("codec", ("raw", "varint", "zero-run"))
@pytest.mark.parametrize("predictor", ("mean", "linear"))
@pytest.mark.parametrize("q", (0.25, 0.1))
@pytest.mark.parametrize("length", (1, 3, 20))
def test_corresponding_public_v2_decisions_and_complete_artifacts(
    mode, codec, predictor, q, length
):
    values = [0.1, 2.3, -1.7, 4.9, 1.0, 1.0, 1.0, 2.0, 0.0]
    ts = core.TimeSeries(values, dt=0.125, t0="inizio Ω", unit="µm/秒")
    if mode == "fixed":
        segmentation = bi.FixedSegmentation(length)
    else:
        segmentation = bi.AdaptiveSegmentation(predictor, length, max(length, 5), 0.5)
    spans = bi.propose_spans(values, segmentation)
    requested = bc.RequestedPlan(
        len(values),
        tuple(bc.RequestedSegment(span, predictor, q) for span in spans),
        codec,
    )
    policy = bp.ResolvedPolicy(
        bp.PolicyRequest(
            epsilon=0.5,
            quantization_steps=(q,),
            allow_short_final_segment=True,
            fixed_segment_length=length,
            adaptive_min_length=length,
            adaptive_max_length=max(length, 5),
            adaptive_guide_predictor=predictor,
        )
    )
    result = v.evaluate_explicit_plan(
        values,
        policy,
        requested,
        dt=ts.dt,
        t0=ts.t0,
        unit=ts.unit,
        segmentation="v2-" + mode,
    )
    assert type(result) is v.AcceptedArtifact, result
    reference = core.encode_timeseries_v2(
        ts,
        segment_mode=mode,
        segment_length=length,
        predictor=predictor,
        C_Q=0,
        Q_MIN=q,
        residual_coding=codec,
        min_segment_length=length,
        max_segment_length=max(length, 5),
        mse_threshold=0.5,
    )
    # Inspect the reference itself: equality is meaningful only for matching
    # partition, predictor, represented Q, all metadata and stream codec.
    checked = v.verify_artifact(
        reference, values, v.ExpectedContext(ts.dt, ts.t0, ts.unit), policy
    )
    assert type(checked) is v.ArtifactVerification
    assert tuple(s.span for s in checked.wire.segments) == spans
    assert checked.wire.codec == codec
    for wire, segment in zip(checked.wire.segments, result.plan.segments):
        assert wire.predictor == segment.requested.predictor == predictor
        assert wire.q == segment.represented_q == policy.effective.quantization_steps[0]
        assert wire.parameters == segment.represented
    assert result.artifact == reference
    assert core.decode_timeseries(result.artifact) == core.decode_timeseries(reference)
    assert result.cost.byte_count == len(result.artifact) == len(reference)
    assert ba.inspect_v2(reference).total_bytes == len(reference)
    assert checked.wire.context == v.ExpectedContext(ts.dt, ts.t0, ts.unit)
