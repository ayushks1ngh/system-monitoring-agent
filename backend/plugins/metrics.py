"""Prometheus metrics — counters and gauges exposed at /metrics."""

from prometheus_client import Counter, Histogram, Gauge, generate_latest

events_processed = Counter(
    "sma_events_processed_total", "Total events processed", ["severity", "category"]
)
investigations_total = Counter(
    "sma_investigations_total", "Total investigations run", ["result"]
)
investigation_duration = Histogram(
    "sma_investigation_duration_seconds", "Investigation duration",
    buckets=[5, 10, 30, 60, 120, 300]
)
remediations_total = Counter(
    "sma_remediations_total", "Remediations executed", ["action", "result"]
)
active_clusters = Gauge(
    "sma_active_clusters", "Number of connected clusters"
)
active_incidents = Gauge(
    "sma_active_incidents", "Number of active incidents"
)
llm_tokens_total = Counter(
    "sma_llm_tokens_total", "LLM tokens used", ["direction"]
)
llm_cost_total = Counter(
    "sma_llm_cost_dollars_total", "Estimated LLM cost in dollars"
)


def get_metrics_text() -> bytes:
    """Generate Prometheus text format metrics."""
    return generate_latest()
