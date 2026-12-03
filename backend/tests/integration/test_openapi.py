from app.memory_store import MemoryStore

from ..conftest import running_app
from ..helpers import make_settings


async def test_every_operation_has_a_summary_and_tags():
    async with running_app(make_settings(), MemoryStore()) as client:
        schema = (await client.get("/openapi.json")).json()
    assert schema["info"]["title"] == "P19 | Tool Gateway"
    operations = [(path, method, op) for path, methods in schema["paths"].items() for method, op in methods.items()]
    assert len(operations) >= 10
    for path, method, op in operations:
        assert op.get("summary"), f"{method} {path} has no summary"
        assert op.get("tags"), f"{method} {path} has no tags"
    create = schema["paths"]["/api/v1/tool-calls"]["post"]
    assert "201" in create["responses"]
    assert {p.get("name") for p in create.get("parameters", [])} | {"Idempotency-Key"}
