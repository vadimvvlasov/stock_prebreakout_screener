import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from screener.api.app import create_app
from screener.api.settings import Settings


class _Item(BaseModel):
    quantity: int


def build_test_app(settings: Settings | None = None, probes=None) -> FastAPI:
    """A fresh app plus routes that exist only in tests."""
    app = create_app(settings or Settings(), probes)

    @app.post("/test/items")
    def create_item(item: _Item) -> dict:
        return {"quantity": item.quantity}

    @app.get("/test/boom")
    def boom() -> None:
        raise RuntimeError("secret-host.internal /etc/passwd postgres://u:p@h/db")

    return app


@pytest.fixture
def client() -> TestClient:
    return TestClient(build_test_app(), raise_server_exceptions=False)
