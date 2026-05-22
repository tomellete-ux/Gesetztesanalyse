from fastapi import FastAPI
from app.law_sync import start_background_sync
from app.storage import init_db, list_gaps, list_laws, list_notifications, priority_report, provider_name, seed_data

app = FastAPI(title="Compliance Intelligence MVP", version="0.1.0")


@app.on_event("startup")
def startup() -> None:
    init_db()
    seed_data()
    start_background_sync()


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "provider": provider_name()}


@app.get("/laws")
def laws() -> list[dict]:
    return list_laws()


@app.get("/gaps")
def gaps() -> list[dict]:
    return list_gaps()


@app.get("/report/priority")
def report_priority() -> dict:
    return priority_report()


@app.get("/notifications")
def notifications() -> list[dict]:
    return list_notifications()
