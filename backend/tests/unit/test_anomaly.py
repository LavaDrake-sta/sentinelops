from app.alerts.anomaly import is_anomalous, robust_score


def test_spike_far_outside_a_steady_baseline_is_anomalous() -> None:
    result = robust_score(60, [10, 11, 12, 10, 11, 12, 10, 11], min_spread=2)

    assert result is not None
    assert result.median == 11
    assert result.score > 4
    assert is_anomalous(result, sensitivity=4, min_delta=10, above=True)


def test_outliers_in_the_baseline_do_not_move_it() -> None:
    # Two old spikes: a mean/stddev baseline would be dragged up; median/MAD is not.
    baseline = [10, 11, 12, 10, 11, 12, 10, 11, 95, 98]
    result = robust_score(60, baseline, min_spread=2)

    assert result is not None and result.median == 11
    assert is_anomalous(result, sensitivity=4, min_delta=10, above=True)


def test_small_change_on_a_flat_server_is_not_an_alert() -> None:
    result = robust_score(6, [2, 2, 2, 2, 2], min_spread=2)

    assert result is not None
    assert result.score == 2  # floored spread keeps the score sane
    assert not is_anomalous(result, sensitivity=4, min_delta=10, above=True)


def test_direction_matters_and_empty_baseline_gives_no_verdict() -> None:
    result = robust_score(5, [50, 51, 49, 50, 52], min_spread=2)

    assert result is not None
    assert not is_anomalous(result, sensitivity=4, min_delta=10, above=True)
    assert is_anomalous(result, sensitivity=4, min_delta=10, above=False)
    assert robust_score(5, [], min_spread=2) is None
