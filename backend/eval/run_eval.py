"""Replayable regression scenarios and a gateway latency probe.

Offline and in-process: fixture tools, an in-memory store and no network. The latency figures
measure gateway overhead only, not a database or a real dependency. Run from the backend folder:

    python -m eval.run_eval            # scenarios -> eval/results.json
    python -m eval.run_eval --load 300 # also record p50/p95/p99 for 300 read calls
"""

import argparse
import asyncio
import hashlib
import json
import platform
import statistics
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import DEFAULT_TENANT_TOOLS, Settings
from app.contracts import Principal, ToolCallRequest
from app.gateway.gateway import Gateway
from app.gateway.policy_ratelimit import RateLimiter
from app.memory_store import MemoryStore
from app.tools import REGISTRY

EVAL_DIR = Path(__file__).resolve().parent
PRINCIPALS = {
    "operator": Principal(tenant_id="learning-lab", caller_id="local-engineer", role="operator"),
    "viewer": Principal(tenant_id="learning-lab", caller_id="support-viewer", role="viewer"),
    "partner": Principal(tenant_id="partner-tenant", caller_id="partner-agent", role="viewer"),
}


def _settings(capacity: float = 1_000_000) -> Settings:
    return Settings(
        database_url="memory://eval",
        auth_keys={},
        tenant_tools={k: frozenset(v) for k, v in DEFAULT_TENANT_TOOLS.items()},
        backoff_base_seconds=0.01,
        backoff_cap_seconds=0.02,
        rate_limit_capacity=capacity,
        rate_limit_refill_per_second=capacity,
    )


def expand(value: Any) -> Any:
    """Expand '@repeat:<char>:<count>' so large inputs stay readable in the dataset."""
    if isinstance(value, str) and value.startswith("@repeat:"):
        _, char, count = value.split(":")
        return char * int(count)
    if isinstance(value, dict):
        return {k: expand(v) for k, v in value.items()}
    if isinstance(value, list):
        return [expand(v) for v in value]
    return value


def load_dataset(path: Path = EVAL_DIR / "scenarios.json") -> tuple[dict, str]:
    raw = path.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def build_request(item: dict, principal: Principal) -> ToolCallRequest:
    body = {
        "tenant_id": principal.tenant_id,
        "caller_id": principal.caller_id,
        "purpose": "Scenario regression run",
        "deadline_seconds": 0.5,
        "max_retries": 1,
    }
    body.update(expand(item["request"]))
    return ToolCallRequest(**body)


def mismatches(expect: dict, record, store: MemoryStore) -> list[str]:
    problems = []
    if record.status != expect["status"]:
        problems.append(f"status {record.status} != {expect['status']}")
    if "decision_code" in expect and (record.decision is None or record.decision.code != expect["decision_code"]):
        problems.append("decision code differs")
    if "error_code" in expect and (record.error is None or record.error.code != expect["error_code"]):
        problems.append("error code differs")
    if "attempts" in expect and record.attempts != expect["attempts"]:
        problems.append(f"attempts {record.attempts} != {expect['attempts']}")
    if "result_is_error" in expect and (record.result is None or record.result.isError != expect["result_is_error"]):
        problems.append("isError differs")
    for key, value in expect.get("structured", {}).items():
        actual = (record.result.structuredContent or {}).get(key) if record.result else None
        if actual != value:
            problems.append(f"structured.{key} {actual!r} != {value!r}")
    if "side_effects" in expect and len(store.side_effects) != expect["side_effects"]:
        problems.append(f"side effects {len(store.side_effects)} != {expect['side_effects']}")
    return problems


async def run_scenarios(dataset: dict | None = None) -> list[dict]:
    dataset = dataset or load_dataset()[0]
    results = []
    for item in dataset["scenarios"]:
        store = MemoryStore()
        settings = _settings()
        gateway = Gateway(settings=settings, registry=REGISTRY, store=store, limiter=RateLimiter(1e6, 1e6))
        principal = PRINCIPALS[item["principal"]]
        request = build_request(item, principal)
        record, _ = await gateway.call(
            request,
            principal,
            idempotency_key=f"eval-{item['id']}",
            request_id=f"eval-{uuid.uuid4()}",
        )
        problems = mismatches(item["expect"], record, store)
        results.append(
            {
                "id": item["id"],
                "passed": not problems,
                "status": record.status,
                "problems": problems,
            }
        )
    return results


async def latency_probe(count: int, concurrency: int = 8) -> dict[str, Any]:
    store = MemoryStore()
    gateway = Gateway(settings=_settings(), registry=REGISTRY, store=store, limiter=RateLimiter(1e6, 1e6))
    principal = PRINCIPALS["operator"]
    samples: list[float] = []
    queue: asyncio.Queue[int] = asyncio.Queue()
    for i in range(count):
        queue.put_nowait(i)

    async def worker() -> None:
        while not queue.empty():
            i = queue.get_nowait()
            request = ToolCallRequest(
                tool="lookup_order",
                arguments={"order_id": "ORD-1001"},
                tenant_id=principal.tenant_id,
                caller_id=principal.caller_id,
                purpose="Latency probe, read tool",
                deadline_seconds=1.0,
                max_retries=0,
            )
            started = time.perf_counter()
            await gateway.call(request, principal, idempotency_key=f"probe-{i}", request_id=f"probe-{i}")
            samples.append((time.perf_counter() - started) * 1000)

    started = time.perf_counter()
    await asyncio.gather(*(worker() for _ in range(concurrency)))
    wall = time.perf_counter() - started
    cuts = statistics.quantiles(samples, n=100, method="inclusive")
    return {
        "calls": count,
        "concurrency": concurrency,
        "tool": "lookup_order (read, fixture)",
        "p50_ms": round(cuts[49], 3),
        "p95_ms": round(cuts[94], 3),
        "p99_ms": round(cuts[98], 3),
        "throughput_per_second": round(count / wall, 1),
        "scope": "in-process gateway overhead with in-memory store; not a database or network benchmark",
    }


async def main_async(load: int) -> dict[str, Any]:
    dataset, digest = load_dataset()
    results = await run_scenarios(dataset)
    report: dict[str, Any] = {
        "dataset": dataset["dataset"],
        "dataset_version": dataset["version"],
        "dataset_sha256": digest,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "environment": {"python": platform.python_version(), "platform": platform.system()},
        "scenarios_total": len(results),
        "scenarios_passed": sum(1 for r in results if r["passed"]),
        "results": results,
    }
    if load:
        report["latency"] = await latency_probe(load)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--load", type=int, default=0, help="read calls for the latency probe (0 to skip)")
    parser.add_argument("--out", type=Path, default=EVAL_DIR / "results.json")
    args = parser.parse_args()
    report = asyncio.run(main_async(args.load))
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"scenarios {report['scenarios_passed']}/{report['scenarios_total']} passed -> {args.out}")
    return 0 if report["scenarios_passed"] == report["scenarios_total"] else 1


if __name__ == "__main__":
    sys.exit(main())
