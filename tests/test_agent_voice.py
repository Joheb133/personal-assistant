from scripts.agent_voice import evaluate


def samples(size, first=1250, stop=7):
    return [{"first_ms": first, "stop_ms": stop} for _ in range(size)]


def test_voice_gate_needs_pairs_and_bounds_both_latency_and_stop():
    assert (
        evaluate({"baseline": samples(19), "candidate": samples(19)})["verdict"]
        == "insufficient"
    )
    baseline = samples(20)
    assert (
        evaluate({"baseline": baseline, "candidate": samples(20, first=1349)})[
            "verdict"
        ]
        == "pass"
    )
    for first, stop in ((1400, 7), (1250, 60)):
        slower = samples(18) + samples(2, first, stop)
        result = evaluate({"baseline": baseline, "candidate": slower})
        assert result["verdict"] == "fail"
        assert result["tolerance_ms"] == 100
        assert result["warm_ms"]["candidate"]["first_ms"]["p95"] == first


def test_voice_tolerance_uses_baseline_variability_only():
    result = evaluate(
        {
            "baseline": samples(10, first=900) + samples(10, first=1700),
            "candidate": samples(20),
        }
    )
    assert result["tolerance_ms"] == 300
