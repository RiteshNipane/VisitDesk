import os
import pytest
from dotenv import load_dotenv
from agent.graph import build_graph
from agent.store import Store


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv("EXTRACTOR", "rules")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")


@pytest.fixture
def world(tmp_path):
    store = Store("sqlite:///" + str(tmp_path / "day.db"))
    yield store, store.seed(), build_graph(store)
    store.db.dispose()


@pytest.fixture
def connected_world():
    load_dotenv()
    if not os.getenv("DATABASE_URL", "").startswith("postgresql") or not os.getenv("MONGO_URI"):
        pytest.skip("Configure both PostgreSQL and MongoDB for the live check")
    store = Store.configured()
    try:
        yield store, store.seed(), build_graph(store)
    finally:
        store.collection.database.client.close()
        store.db.dispose()
