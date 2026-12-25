"""Bounded, per-process telemetry. All updates run on the application event loop."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from time import monotonic
from typing import Iterator


@dataclass
class Operation:
    calls: int = 0
    failures: int = 0
    in_flight: int = 0
    total_ms: int = 0
    last_duration_ms: int | None = None
    last_success_at: str | None = None
    last_failure_at: str | None = None
    last_started_at: str | None = None
    # Non-cumulative buckets, in milliseconds. Keep memory independent of traffic.
    duration_buckets: dict[str, int] = field(default_factory=lambda: {
        '100': 0, '500': 0, '1000': 0, '5000': 0, '15000': 0, 'inf': 0,
    })

    @contextmanager
    def measure(self) -> Iterator[None]:
        started = monotonic()
        self.last_started_at = datetime.now(timezone.utc).isoformat()
        self.in_flight += 1
        try:
            yield
        except Exception:
            self._finish(started)
            self.failures += 1
            self.last_failure_at = datetime.now(timezone.utc).isoformat()
            raise
        else:
            self.last_success_at = datetime.now(timezone.utc).isoformat()
        finally:
            self.in_flight -= 1
        self._finish(started)

    def _finish(self, started: float) -> None:
        elapsed = round((monotonic() - started) * 1000)
        self.calls += 1
        self.total_ms += elapsed
        self.last_duration_ms = elapsed
        for bound in self.duration_buckets:
            if elapsed <= float(bound):
                self.duration_buckets[bound] += 1
                break

    def snapshot(self) -> dict:
        return {**asdict(self), 'failure_rate': self.failures / self.calls if self.calls else None}
