"""Anomaly detection against a server's own recent behaviour.

A fixed threshold ("CPU > 90%") misses problems on a server that normally idles at 5%
and suddenly sits at 60%. Here the baseline is the server's own last 24 hours, and the
question is "how unusual is the last few minutes compared with that?".

Robust z-score: median and MAD (median absolute deviation) instead of mean and standard
deviation, so the baseline is not dragged around by the very spikes we try to detect.
1.4826 x MAD estimates the standard deviation for normally distributed data, so the
score reads like an ordinary z-score.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass

MAD_TO_SIGMA = 1.4826


@dataclass(frozen=True, slots=True)
class AnomalyResult:
    current: float
    median: float
    spread: float  # robust standard deviation
    score: float  # signed: positive = above normal


def robust_score(
    current: float,
    baseline: list[float],
    *,
    min_spread: float,
) -> AnomalyResult | None:
    """None when there is no baseline to compare with.

    `min_spread` floors the spread: on a perfectly flat baseline (MAD = 0) any wiggle
    would otherwise be "infinitely" unusual.
    """
    if not baseline:
        return None
    median = statistics.median(baseline)
    mad = statistics.median(abs(v - median) for v in baseline)
    spread = max(MAD_TO_SIGMA * mad, min_spread)
    return AnomalyResult(
        current=current, median=median, spread=spread, score=(current - median) / spread
    )


def is_anomalous(
    result: AnomalyResult, *, sensitivity: float, min_delta: float, above: bool
) -> bool:
    """`sensitivity` is the score to exceed (e.g. 4 = four robust standard deviations).

    `min_delta` also requires a practically meaningful difference in the metric's own
    units, so 2% -> 6% CPU on a very quiet server is not an alert.
    """
    delta = result.current - result.median
    if above:
        return result.score >= sensitivity and delta >= min_delta
    return result.score <= -sensitivity and -delta >= min_delta
