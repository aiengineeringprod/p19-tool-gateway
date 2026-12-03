import hmac
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy.exc import SQLAlchemyError

from .config import Settings
from .contracts import (
    CONTRACT_VERSION,
    ERROR_TAXONOMY,
    AuditEvent,
    DomainError,
    ErrorResponse,
    Principal,
    TaxonomyEntry,
    ToolCallRecord,
    ToolCallRequest,
    ToolCatalogEntry,
)
from .db import Store
from .gateway.gateway import Gateway
from .gateway.policy_ratelimit import RateLimiter
from .telemetry import configure_tracing
from .tools import REGISTRY

logger = logging.getLogger("p19")
api_key = APIKeyHeader(name="X-API-Key", auto_error=False)

SOURCE_MODULES = {
    "gateway": "gateway/gateway.py",
    "allowlist": "gateway/policy_allowlist.py",
    "schema": "gateway/policy_schema.py",
    "payload": "gateway/policy_payload.py",
    "ratelimit": "gateway/policy_ratelimit.py",
    "timeout": "gateway/policy_timeout.py",
    "redaction": "gateway/policy_redaction.py",
    "audit": "gateway/audit.py",
    "tool_base": "tools/base.py",
    "lookup_order": "tools/lookup_order.py",
    "search_kb": "tools/search_kb.py",
    "create_ticket": "tools/create_ticket.py",
    "contracts": "contracts.py",
    "db": "db.py",
    "main": "main.py",
}


async def authenticate(request: Request, key: Annotated[str | None, Depends(api_key)]) -> Principal:
    if key:
        for configured, principal in request.app.state.settings.auth_keys.items():
            if hmac.compare_digest(key, configured):
                return principal
    raise DomainError(401, "AUTHENTICATION_REQUIRED", "Provide a valid X-API-Key")


Identity = Annotated[Principal, Depends(authenticate)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[\w.-]+$")]


def create_app(settings: Settings | None = None, store: Any | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configured = settings or Settings.from_env()
        app.state.settings = configured
        app.state.store = store or Store(configured.database_url, configured.stale_after_seconds)
        app.state.limiter = RateLimiter(configured.rate_limit_capacity, configured.rate_limit_refill_per_second)
        app.state.gateway = Gateway(
            settings=configured, registry=REGISTRY, store=app.state.store, limiter=app.state.limiter
        )
        tracing = configure_tracing()
        try:
            await app.state.store.initialize()
            yield
        finally:
            await app.state.store.close()
            if tracing:
                tracing.shutdown()

    app = FastAPI(
        title="P19 | Tool Gateway",
        version="1.0.0",
        description=(
            "One gateway in front of every tool. Each call passes authentication, a deny-by-default "
            "allowlist, payload bounds, JSON Schema validation, a rate limit, a deadline with bounded "
            "read retries, secret redaction and an audit record. Tool calls follow MCP tools/call "
            "semantics: name, arguments, and a result with content, structuredContent and isError. "
            "All operations require X-API-Key. POST /api/v1/tool-calls requires Idempotency-Key. "
            "Outcomes are recorded with status and stage evidence, so a denied call returns 201 with "
            "status denied, not an HTTP error."
        ),
        lifespan=lifespan,
        responses={code: {"model": ErrorResponse} for code in (401, 403, 409, 413, 422, 429, 500)},
        swagger_ui_parameters={"persistAuthorization": False},
        openapi_tags=[
            {
                "name": "Tool calls",
                "description": "Call a tool through the gateway and read its records.",
            },
            {
                "name": "Catalogue",
                "description": "MCP-shaped tool definitions with a per-caller decision.",
            },
            {
                "name": "Audit",
                "description": "Structured audit events. Tenant-scoped; viewers see their own calls.",
            },
            {
                "name": "Policy",
                "description": "Active policy version, allowlists and limits. No secrets.",
            },
            {"name": "Contracts", "description": "Error taxonomy and contract version."},
            {"name": "Operations", "description": "Health, readiness and metrics."},
            {"name": "Knowledge", "description": "Allowlisted learning source."},
            {"name": "Session", "description": "Authenticated identity."},
        ],
    )

    @app.middleware("http")
    async def correlation(request: Request, call_next):
        request.state.request_id = str(uuid4())
        length = request.headers.get("content-length")
        limit = request.app.state.settings.max_body_bytes if hasattr(request.app.state, "settings") else 65536
        if length and length.isdigit() and int(length) > limit:
            response = error_response(request, 413, "PAYLOAD_TOO_LARGE", f"Request body exceeds {limit} bytes")
        else:
            response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    def error_response(request: Request, status: int, code: str, message: str):
        return JSONResponse(
            status_code=status,
            content={
                "error": {"code": code, "message": message},
                "request_id": getattr(request.state, "request_id", str(uuid4())),
            },
        )

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        logger.warning("request_rejected code=%s request_id=%s", exc.code, request.state.request_id)
        return error_response(request, exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Never echo request input: arguments and prompts are untrusted content.
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())[:300]
        logger.warning("validation_rejected request_id=%s", request.state.request_id)
        return error_response(request, 422, "VALIDATION_FAILED", f"Invalid fields: {fields}")

    @app.exception_handler(RecursionError)
    async def too_deep(request: Request, exc: RecursionError):
        logger.warning("payload_too_deep request_id=%s", request.state.request_id)
        return error_response(request, 422, "PAYLOAD_TOO_DEEP", "Request JSON nests too deeply")

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        logger.error("request_failed type=%s request_id=%s", type(exc).__name__, request.state.request_id)
        return error_response(request, 500, "INTERNAL_FAILURE", "See server logs using request_id")

    @app.get("/health/live", tags=["Operations"], summary="Process liveness")
    async def live() -> dict[str, str]:
        return {"status": "alive", "version": "1.0.0", "contract": CONTRACT_VERSION}

    @app.get("/health/ready", tags=["Operations"], summary="Database readiness")
    async def ready(request: Request) -> dict[str, str]:
        try:
            await request.app.state.store.ready()
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            logger.error("readiness_failed type=%s", type(exc).__name__)
            raise DomainError(503, "DATABASE_UNAVAILABLE", "Database is not ready") from exc
        return {"status": "ready"}

    @app.get("/api/v1/session", tags=["Session"], summary="Authenticated identity")
    async def session(principal: Identity) -> Principal:
        return principal

    @app.get(
        "/api/v1/tools",
        response_model=list[ToolCatalogEntry],
        tags=["Catalogue"],
        summary="MCP tool definitions and whether this caller may use each one",
        description="Each entry carries the MCP Tool fields (name, title, description, inputSchema, annotations) plus allowed_for_caller.",  # noqa: E501
    )
    async def tools(request: Request, principal: Identity) -> list[ToolCatalogEntry]:
        return request.app.state.gateway.catalog(principal)

    @app.get(
        "/api/v1/policy",
        tags=["Policy"],
        summary="Active policy version, allowlists and limits",
        description="Deny-by-default allowlists per tenant and role, plus size, depth, deadline and rate limits.",
    )
    async def policy(request: Request, principal: Identity) -> dict[str, Any]:
        return request.app.state.gateway.policy_summary()

    @app.get(
        "/api/v1/taxonomy",
        response_model=list[TaxonomyEntry],
        tags=["Contracts"],
        summary="Normalised error taxonomy",
    )
    async def taxonomy(principal: Identity) -> list[TaxonomyEntry]:
        return [
            TaxonomyEntry(category=category, retryable=retryable, http_status=status, meaning=meaning)
            for category, (retryable, status, meaning) in ERROR_TAXONOMY.items()
        ]

    @app.post(
        "/api/v1/tool-calls",
        response_model=ToolCallRecord,
        status_code=201,
        tags=["Tool calls"],
        summary="Call one tool through the gateway",
        description=(
            "Runs the full gateway pipeline and returns the record with stage evidence. Denials, "
            "validation rejections, timeouts and unknown outcomes are records with status set, returned "
            "with 201. A replay with the same Idempotency-Key and payload returns 200 with the stored "
            "record. Reusing the key with a different payload returns 409. Simulation requires the "
            "operator role. Rate-limited calls return 429."
        ),
        responses={
            201: {"description": "Call recorded with its outcome"},
            200: {"description": "Replay of a stored call"},
        },
    )
    async def create_tool_call(
        body: ToolCallRequest,
        request: Request,
        response: Response,
        principal: Identity,
        idempotency_key: IdempotencyKey,
    ) -> ToolCallRecord:
        if body.tenant_id != principal.tenant_id or body.caller_id != principal.caller_id:
            raise DomainError(403, "IDENTITY_MISMATCH", "Tenant and caller must match the credential")
        if body.simulate != "none" and principal.role != "operator":
            raise DomainError(403, "SIMULATION_NOT_PERMITTED", "Fault simulation requires the operator role")
        record, created = await request.app.state.gateway.call(
            body, principal, idempotency_key=idempotency_key, request_id=request.state.request_id
        )
        if not created:
            response.status_code = 200
        response.headers["Location"] = f"/api/v1/tool-calls/{record.id}"
        return record

    @app.get(
        "/api/v1/tool-calls",
        response_model=list[ToolCallRecord],
        tags=["Tool calls"],
        summary="Latest 50 tool calls in the authenticated tenant",
    )
    async def list_tool_calls(request: Request, principal: Identity) -> list[ToolCallRecord]:
        return await request.app.state.store.list(principal.tenant_id)

    @app.get(
        "/api/v1/tool-calls/{call_id}",
        response_model=ToolCallRecord,
        tags=["Tool calls"],
        summary="One tool call with stages, decision, result and error",
    )
    async def get_tool_call(call_id: UUID, request: Request, principal: Identity) -> ToolCallRecord:
        return await request.app.state.store.get(str(call_id), principal.tenant_id)

    @app.get(
        "/api/v1/audit",
        response_model=list[AuditEvent],
        tags=["Audit"],
        summary="Latest 100 audit events visible to the caller",
        description="Operators see every event in their tenant. Viewers see events for their own caller ID only.",
    )
    async def audit(request: Request, principal: Identity) -> list[dict]:
        caller = None if principal.role == "operator" else principal.caller_id
        return await request.app.state.store.list_audit(principal.tenant_id, caller)

    @app.get("/api/v1/code/{module}", tags=["Knowledge"], summary="Allowlisted learning source")
    async def code(module: str, principal: Identity) -> dict[str, str]:
        if module not in SOURCE_MODULES:
            raise DomainError(404, "MODULE_NOT_FOUND", f"Choose one of: {', '.join(SOURCE_MODULES)}")
        path = Path(__file__).parent / SOURCE_MODULES[module]
        return {
            "module": f"app/{SOURCE_MODULES[module]}",
            "source": path.read_text(encoding="utf-8"),
        }

    @app.get("/metrics", tags=["Operations"], summary="Operator-only Prometheus metrics")
    async def metrics(principal: Identity) -> Response:
        if principal.role != "operator":
            raise DomainError(403, "OPERATOR_REQUIRED", "Metrics require the operator role")
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    return app


app = create_app()
