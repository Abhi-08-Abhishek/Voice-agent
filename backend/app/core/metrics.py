from __future__ import annotations

import threading
from collections import defaultdict

_HISTOGRAM_BUCKETS: tuple[float, ...] = (0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)


class MetricsRegistry:
    """Thread-safe Prometheus text-format registry for FastAPI control-plane telemetry."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._request_counts: dict[tuple[str, str, str], int] = defaultdict(int)
        self._duration_buckets: dict[tuple[str, float], int] = defaultdict(int)
        self._duration_sum: dict[str, float] = defaultdict(float)
        self._duration_total: dict[str, int] = defaultdict(int)

    def observe_http_request(
        self,
        *,
        method: str,
        path: str,
        status_code: int,
        duration_seconds: float,
    ) -> None:
        norm_path = path
        with self._lock:
            method = method.upper()
            if method not in {
                "GET",
                "POST",
                "PUT",
                "PATCH",
                "DELETE",
                "OPTIONS",
                "HEAD",
                "CONNECT",
                "TRACE",
            }:
                method = "OTHER"
            self._request_counts[(method, norm_path, str(status_code))] += 1
            self._duration_sum[norm_path] += max(0.0, duration_seconds)
            self._duration_total[norm_path] += 1
            for bound in _HISTOGRAM_BUCKETS:
                if duration_seconds <= bound:
                    self._duration_buckets[(norm_path, bound)] += 1

    def render_prometheus(
        self,
        *,
        active_calls: int = 0,
        running_campaigns: int = 0,
        pending_call_jobs: int = 0,
    ) -> str:
        """Render HTTP request stats and live telephony gauges in Prometheus 0.0.4 format."""
        lines = [
            "# HELP voice_platform_http_requests_total Total HTTP requests handled by backend API",
            "# TYPE voice_platform_http_requests_total counter",
        ]
        with self._lock:
            for (method, path, code), count in sorted(self._request_counts.items()):
                lines.append(
                    f'voice_platform_http_requests_total{{method="{method}",'
                    f'path="{path}",status="{code}"}} {count}'
                )

            lines.extend(
                [
                    "# HELP voice_platform_http_request_duration_seconds "
                    "HTTP request duration histogram",
                    "# TYPE voice_platform_http_request_duration_seconds histogram",
                ]
            )
            for path in sorted(self._duration_total.keys()):
                for bound in _HISTOGRAM_BUCKETS:
                    c = self._duration_buckets.get((path, bound), 0)
                    lines.append(
                        f'voice_platform_http_request_duration_seconds_bucket{{path="{path}",'
                        f'le="{bound}"}} {c}'
                    )
                total = self._duration_total[path]
                lines.append(
                    f'voice_platform_http_request_duration_seconds_bucket{{path="{path}",'
                    f'le="+Inf"}} {total}'
                )
                lines.append(
                    f'voice_platform_http_request_duration_seconds_sum{{path="{path}"}} '
                    f"{self._duration_sum[path]:.6f}"
                )
                lines.append(
                    f'voice_platform_http_request_duration_seconds_count{{path="{path}"}} {total}'
                )

        lines.extend(
            [
                "# HELP voice_platform_active_calls Current initiated/ringing/in-progress calls",
                "# TYPE voice_platform_active_calls gauge",
                f"voice_platform_active_calls {active_calls}",
                "# HELP voice_platform_running_campaigns Campaigns currently in running status",
                "# TYPE voice_platform_running_campaigns gauge",
                f"voice_platform_running_campaigns {running_campaigns}",
                "# HELP voice_platform_pending_call_jobs Queued or dispatching outbound call jobs",
                "# TYPE voice_platform_pending_call_jobs gauge",
                f"voice_platform_pending_call_jobs {pending_call_jobs}",
            ]
        )
        return "\n".join(lines) + "\n"


metrics_registry = MetricsRegistry()
