"""Delta tracking for polling data."""

import statistics
from collections import deque
from typing import Any


class Aggregator:
    """Rolling window aggregator for numeric field statistics."""

    def __init__(self, window_size: int = 20):
        self._window_size = window_size
        self._samples: dict[str, deque[float]] = {}

    def update(self, data: dict) -> dict[str, float]:
        result: dict[str, float] = {}
        for k, v in data.items():
            if isinstance(v, (int, float)):
                samples = self._samples.setdefault(k, deque(maxlen=self._window_size))
                samples.append(float(v))
                if len(samples) >= 2:
                    result[f"{k}_mean"] = statistics.mean(samples)
                    result[f"{k}_min"] = min(samples)
                    result[f"{k}_max"] = max(samples)
                    result[f"{k}_stddev"] = statistics.stdev(samples)
        return result

    def field_count(self, field: str) -> int:
        return len(self._samples.get(field, []))


class DeltaTracker:
    """Remember the last reading and report what moved.

    ``update()`` returns numeric differences for the ``--delta`` table.
    ``changed()`` answers "is this a different reading?", and export uses it to
    decide whether to write at all, so it compares every field the model holds:
    a water sub-meter only appears in ``external`` and a changed model name or
    message is a changed reading too (issue #62).
    """

    def __init__(self, fields: list[str] | None = None):
        self.fields = fields
        self._previous: dict[str, Any] = {}

    def _tracked(self, key: str) -> bool:
        return self.fields is None or key in self.fields

    def update(self, data: dict) -> dict[str, tuple]:
        changes = {}
        for k, v in data.items():
            if not self._tracked(k):
                continue
            prev = self._previous.get(k)
            if prev is not None and isinstance(v, (int, float)) and isinstance(
                prev, (int, float)
            ):
                number = v if isinstance(v, float) else float(v)
                if number != prev:
                    changes[k] = (prev, number, number - prev)
                self._previous[k] = number
            else:
                self._previous[k] = v
        return changes

    def changed(self, data: dict) -> bool:
        for k, v in data.items():
            if not self._tracked(k):
                continue
            if k in self._previous and self._previous[k] != v:
                return True
        return False
