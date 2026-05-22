import os

os.environ["SUPABASE_URL"] = ""
os.environ["SUPABASE_PUBLISHABLE_KEY"] = ""
os.environ["SUPABASE_ANON_KEY"] = ""
os.environ["LAW_SYNC_INTERVAL_HOURS"] = "0"

from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_laws_endpoint() -> None:
    response = client.get("/laws")
    assert response.status_code == 200
    assert len(response.json()) >= 1
