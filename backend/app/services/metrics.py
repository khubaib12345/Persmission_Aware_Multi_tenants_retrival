"""In-process latency metrics (P50/P95/P99) for operational visibility."""

from __future__ import annotations

import threading
from collections import defaultdict, deque
from statistics import mean

_MAX_SAMPLES = 2000
_lock = threading.Lock()
_samples: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=_MAX_SAMPLES))
_errors: dict[str, int] = defaultdict(int)
_total_requests = 0


def record_request(*, method: str, path: str, status_code: int, duration_ms: float) -> None:
    global _total_requests
    key = f"{method} {path}"
    with _lock:
        _samples[key].append(duration_ms)
        _samples["__all__"].append(duration_ms)
        _total_requests += 1
        if status_code >= 400:
            _errors[key] += 1


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return round(ordered[index], 2)


def snapshot() -> dict[str, object]:
    with _lock:
        all_values = list(_samples.get("__all__", []))
        per_route = {
            key: {
                "count": len(values),
                "p50_ms": _percentile(list(values), 0.50),
                "p95_ms": _percentile(list(values), 0.95),
                "p99_ms": _percentile(list(values), 0.99),
                "errors": _errors.get(key, 0),
            }
            for key, values in _samples.items()
            if key != "__all__"
        }
    return {
        "total_requests": _total_requests,
        "p50_ms": _percentile(all_values, 0.50),
        "p95_ms": _percentile(all_values, 0.95),
        "p99_ms": _percentile(all_values, 0.99),
        "mean_ms": round(mean(all_values), 2) if all_values else None,
        "routes": per_route,
        "note": "Process-local ring buffer since last restart; not a durable metrics store.",
    }


def reset() -> None:
    global _total_requests
    with _lock:
        _samples.clear()
        _errors.clear()
        _total_requests = 0
