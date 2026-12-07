from collections import deque
from itertools import islice

from sentinel_agent.schemas import Snapshot


class SnapshotBuffer:
    """Bounded FIFO of snapshots waiting to be sent.

    When the API is unreachable the agent keeps collecting. Memory must stay bounded,
    so once full the *oldest* snapshot is dropped: during an outage the most recent
    state is the most valuable. `dropped` counts losses so they can be logged.
    """

    def __init__(self, max_size: int) -> None:
        if max_size < 1:
            raise ValueError("max_size must be >= 1")
        self._items: deque[Snapshot] = deque(maxlen=max_size)
        self.dropped = 0

    def __len__(self) -> int:
        return len(self._items)

    @property
    def max_size(self) -> int:
        return self._items.maxlen or 0

    def append(self, snapshot: Snapshot) -> None:
        if len(self._items) == self.max_size:
            self.dropped += 1
        self._items.append(snapshot)

    def peek(self, count: int) -> list[Snapshot]:
        """Oldest `count` items, without removing them (removed only after a successful send)."""
        return list(islice(self._items, count))

    def discard(self, count: int) -> None:
        for _ in range(min(count, len(self._items))):
            self._items.popleft()
