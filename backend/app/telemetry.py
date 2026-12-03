import os

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from prometheus_client import Counter, Histogram

tracer = trace.get_tracer("p19-tool-gateway", "1.0.0")
tool_calls = Counter("p19_tool_calls", "Terminal tool-call outcomes", ["tool", "status"])
denials = Counter("p19_policy_denials", "Policy denials by code", ["code"])
attempts = Counter("p19_tool_attempts", "Tool execution attempts by outcome", ["tool", "outcome"])
rate_limited = Counter("p19_rate_limited", "Requests refused by the rate limiter", ["tool"])
duration = Histogram(
    "p19_tool_call_duration_seconds",
    "End-to-end gateway latency, including policy, retries and audit",
    ["tool"],
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10),
)


def configure_tracing():
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    provider = TracerProvider(resource=Resource.create({"service.name": "p19-tool-gateway"}))
    trace.set_tracer_provider(provider)
    if not endpoint:
        return provider
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")))
    return provider
