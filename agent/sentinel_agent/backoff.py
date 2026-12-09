import random
from collections.abc import Callable


class Backoff:
    """Exponential backoff with "equal jitter".

    delay = half of the exponential step + a random part of the other half.
    The exponential part stops a struggling API from being hammered; the jitter stops
    hundreds of agents that lost the API at the same moment from all retrying in sync
    (the "thundering herd"). Equal jitter, unlike full jitter, guarantees a minimum wait.
    """

    def __init__(self, base: float, cap: float, rng: Callable[[], float] = random.random) -> None:
        self._base = base
        self._cap = cap
        self._rng = rng
        self.attempt = 0

    def next_delay(self) -> float:
        step = min(self._cap, self._base * float(2**self.attempt))
        self.attempt += 1
        return step / 2 + self._rng() * step / 2

    def reset(self) -> None:
        self.attempt = 0
