from collections import deque
from itertools import islice


class BoundedBuffer[T]:
    """Bounded FIFO of items waiting to be sent (snapshots or log entries).

    When the API is unreachable the agent keeps collecting. Memory must stay bounded,
    so once full the *oldest* item is dropped: during an outage the most recent state
    is the most valuable. `dropped` counts losses so they can be logged.
    """

    def __init__(self, max_size: int) -> None:
        if max_size < 1:
            raise ValueError("max_size must be >= 1")
        self._items: deque[T] = deque(maxlen=max_size)
        self.dropped = 0

    def __len__(self) -> int:
        return len(self._items)

    @property
    def max_size(self) -> int:
        return self._items.maxlen or 0

    def append(self, item: T) -> None:
        if len(self._items) == self.max_size:
            self.dropped += 1
        self._items.append(item)

    def extend(self, items: list[T]) -> None:
        for item in items:
            self.append(item)

    def peek(self, count: int) -> list[T]:
        """Oldest `count` items, without removing them (removed only after a successful send)."""
        return list(islice(self._items, count))

    def discard(self, count: int) -> None:
        for _ in range(min(count, len(self._items))):
            self._items.popleft()


# Kept for readability at call sites and in tests.
SnapshotBuffer = BoundedBuffer
