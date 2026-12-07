import pytest

from sentinel_agent.backoff import Backoff
from sentinel_agent.buffer import SnapshotBuffer
from tests.fakes import make_snapshot


def test_buffer_is_fifo_and_peek_does_not_remove() -> None:
    buffer = SnapshotBuffer(10)
    for minute in range(3):
        buffer.append(make_snapshot(minute))

    assert [s.uptime_seconds for s in buffer.peek(2)] == [100, 101]
    assert len(buffer) == 3

    buffer.discard(2)

    assert [s.uptime_seconds for s in buffer.peek(10)] == [102]


def test_full_buffer_drops_oldest_and_counts_losses() -> None:
    buffer = SnapshotBuffer(3)
    for minute in range(5):
        buffer.append(make_snapshot(minute))

    assert len(buffer) == 3
    assert buffer.dropped == 2
    assert [s.uptime_seconds for s in buffer.peek(3)] == [102, 103, 104]


def test_discard_more_than_available_is_safe() -> None:
    buffer = SnapshotBuffer(3)
    buffer.append(make_snapshot())

    buffer.discard(10)

    assert len(buffer) == 0


def test_buffer_rejects_zero_capacity() -> None:
    with pytest.raises(ValueError, match="max_size"):
        SnapshotBuffer(0)


@pytest.mark.parametrize(("rng", "expected"), [(0.0, [1, 2, 4, 8, 8]), (1.0, [2, 4, 8, 16, 16])])
def test_backoff_grows_exponentially_with_equal_jitter_and_caps(
    rng: float, expected: list[float]
) -> None:
    backoff = Backoff(base=2, cap=16, rng=lambda: rng)

    assert [backoff.next_delay() for _ in range(5)] == expected


def test_backoff_reset_starts_over() -> None:
    backoff = Backoff(base=2, cap=60, rng=lambda: 0.0)
    backoff.next_delay()
    backoff.next_delay()

    backoff.reset()

    assert backoff.attempt == 0
    assert backoff.next_delay() == 1
