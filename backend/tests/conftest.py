import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest
import pytest_asyncio

from app.main import create_app
from app.memory_store import MemoryStore

from .helpers import make_settings


@asynccontextmanager
async def running_app(settings, store):
    app = create_app(settings, store)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


@pytest_asyncio.fixture
async def memory_client() -> AsyncIterator[tuple[httpx.AsyncClient, MemoryStore]]:
    store = MemoryStore()
    async with running_app(make_settings(), store) as client:
        yield client, store


@pytest.fixture
def test_database_url() -> str:
    url = os.getenv("TEST_DATABASE_URL", "")
    if "p19_test" not in url:
        pytest.skip("Set TEST_DATABASE_URL to a database whose name starts with p19_test")
    return url
