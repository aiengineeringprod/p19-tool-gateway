from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.gateway.gateway import Gateway
from app.gateway.policy_ratelimit import RateLimiter
from app.memory_store import MemoryStore
from app.tools import REGISTRY

from ..helpers import OPERATOR, make_request, make_settings


async def test_gateway_emits_ingress_policy_validation_execution_and_audit_spans():
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        provider = TracerProvider()
        trace.set_tracer_provider(provider)
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    gateway = Gateway(settings=make_settings(), registry=REGISTRY, store=MemoryStore(), limiter=RateLimiter(100, 100))
    record, _ = await gateway.call(make_request(), OPERATOR, idempotency_key="trace-1", request_id="t1")

    names = {span.name for span in exporter.get_finished_spans()}
    for expected in ("gateway.ingress", "policy.check", "validate.schema", "tool.execute", "audit.persist"):
        assert expected in names, expected
    assert record.trace_id != "0" * 32
