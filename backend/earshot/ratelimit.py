"""Counts failed logins in a sliding window. Kept in memory, so the limit applies per Cloud Run instance."""
import time
from collections import OrderedDict, deque
from threading import Lock

WINDOW_S = 900
MAX_KEYS = 10_000  # bounds memory when an attacker rotates emails
_failures: OrderedDict[str, deque[float]] = OrderedDict()
_lock = Lock()


def blocked(limits: dict[str, int], now: float | None = None) -> bool:
    now = time.monotonic() if now is None else now
    with _lock:
        for key, limit in limits.items():
            times = _failures.get(key)
            while times and times[0] <= now - WINDOW_S:
                times.popleft()
            if times and len(times) >= limit:
                return True
    return False


def record(keys, now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    with _lock:
        for key in keys:
            _failures.setdefault(key, deque(maxlen=100)).append(now)
            _failures.move_to_end(key)
        while len(_failures) > MAX_KEYS:
            _failures.popitem(last=False)


def reset() -> None:
    with _lock:
        _failures.clear()
