import argparse
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.storage import IS_SUPABASE, PROJECT_ROOT, SUPABASE_PUBLISHABLE_KEY, SUPABASE_URL, supabase_get_optional

LAW_WATCHLIST_PATH = PROJECT_ROOT / "data" / "law_watchlist.json"
WRITE_KEY = os.getenv("SUPABASE_WRITE_KEY", "").strip() or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip() or SUPABASE_PUBLISHABLE_KEY
WRITE_ENABLED = os.getenv("LAW_SYNC_WRITE_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
SYNC_INTERVAL_HOURS = float(os.getenv("LAW_SYNC_INTERVAL_HOURS", "0") or 0)
MAX_CONTENT_CHARS = int(os.getenv("LAW_SYNC_MAX_CONTENT_CHARS", "200000") or 200000)


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = False
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in {"script", "style", "noscript"}:
            self._skip = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style", "noscript"}:
            self._skip = False

    def handle_data(self, data: str) -> None:
        if not self._skip:
            text = data.strip()
            if text:
                self._chunks.append(text)

    def text(self) -> str:
        return re.sub(r"\s+", " ", " ".join(self._chunks)).strip()


@dataclass
class SyncResult:
    law_id: str
    title: str
    status: str
    changed: bool = False
    error: str | None = None


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def fetch_source_text(url: str) -> str:
    request = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; ComplianceLawSync/0.1; +internal compliance monitoring)",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,text/plain;q=0.8,*/*;q=0.5",
            "Accept-Language": "de-DE,de;q=0.9,en;q=0.7",
        },
    )
    with urlopen(request, timeout=30) as response:
        raw = response.read(MAX_CONTENT_CHARS * 2)
        content_type = response.headers.get("Content-Type", "")

    text = raw.decode("utf-8", errors="replace")
    if "html" not in content_type and "xml" not in content_type:
        return re.sub(r"\s+", " ", text).strip()[:MAX_CONTENT_CHARS]

    parser = TextExtractor()
    parser.feed(text)
    return parser.text()[:MAX_CONTENT_CHARS]


def content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def rest_request(method: str, table: str, payload: Any | None = None, params: dict[str, str] | None = None) -> Any:
    if not IS_SUPABASE:
        raise RuntimeError("Supabase is not configured.")
    if not WRITE_KEY:
        raise RuntimeError("No Supabase write key configured.")

    query = f"?{urlencode(params or {})}" if params else ""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(
        f"{SUPABASE_URL}/rest/v1/{table}{query}",
        data=data,
        method=method,
        headers={
            "apikey": WRITE_KEY,
            "Authorization": f"Bearer {WRITE_KEY}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Prefer": "resolution=merge-duplicates,return=representation",
        },
    )
    try:
        with urlopen(request, timeout=30) as response:
            body = response.read().decode("utf-8")
            return json.loads(body) if body else None
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Supabase write returned HTTP {exc.code}: {body}") from exc
    except URLError as exc:
        raise RuntimeError(f"Supabase write connection failed: {exc.reason}") from exc


def upsert_law(law: dict[str, Any]) -> None:
    rest_request("POST", "laws", law, {"on_conflict": "id"})


def upsert_law_content(law: dict[str, Any], content: str, status: str = "ok", error: str | None = None) -> None:
    payload = {
        "law_id": law["id"],
        "title": law.get("name") or law.get("title"),
        "source": law.get("source"),
        "source_url": law.get("url"),
        "effective_date": law.get("inkrafttreten") or law.get("effective_date"),
        "content_text": content,
        "content_hash": content_hash(content) if content else None,
        "checked_at": utc_now(),
        "source_status": status,
        "source_error": error,
    }
    rest_request("POST", "law_content", payload, {"on_conflict": "law_id"})


def load_watchlist() -> list[dict[str, Any]]:
    if not LAW_WATCHLIST_PATH.exists():
        return []
    return json.loads(LAW_WATCHLIST_PATH.read_text(encoding="utf-8"))


def current_law_ids() -> set[str]:
    return {row["id"] for row in supabase_get_optional("laws", {"select": "id"})}


def import_watchlist(dry_run: bool = True) -> list[SyncResult]:
    existing_ids = current_law_ids()
    results: list[SyncResult] = []
    for law in load_watchlist():
        is_new = law["id"] not in existing_ids
        if is_new and not dry_run and WRITE_ENABLED:
            upsert_law(law)
        results.append(SyncResult(law["id"], law.get("name", law["id"]), "new" if is_new else "exists", changed=is_new))
    return results


def sync_law_content(limit: int | None = None, dry_run: bool = True) -> list[SyncResult]:
    laws = supabase_get_optional("laws", {"select": "id,name,source,url,inkrafttreten", "order": "inkrafttreten.desc"})
    if limit:
        laws = laws[:limit]

    results: list[SyncResult] = []
    for law in laws:
        title = law.get("name", law["id"])
        url = law.get("url")
        if not url:
            results.append(SyncResult(law["id"], title, "skipped", error="missing source URL"))
            continue

        try:
            content = fetch_source_text(url)
            if not content:
                results.append(SyncResult(law["id"], title, "skipped", error="empty source content"))
                continue
            if not dry_run and WRITE_ENABLED:
                upsert_law_content(law, content)
            results.append(SyncResult(law["id"], title, "content_fetched", changed=not dry_run and WRITE_ENABLED))
        except Exception as exc:
            if not dry_run and WRITE_ENABLED:
                try:
                    upsert_law_content(law, "", "error", str(exc))
                except Exception:
                    pass
            results.append(SyncResult(law["id"], title, "error", error=str(exc)))
    return results


def run_sync(limit: int | None = None, dry_run: bool = True) -> list[SyncResult]:
    if not IS_SUPABASE:
        raise RuntimeError("Supabase API is not configured. Set SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY.")
    return import_watchlist(dry_run=dry_run) + sync_law_content(limit=limit, dry_run=dry_run)


def start_background_sync() -> None:
    if SYNC_INTERVAL_HOURS <= 0:
        return

    def worker() -> None:
        while True:
            try:
                run_sync(dry_run=not WRITE_ENABLED)
            except Exception as exc:
                print(f"law sync failed: {exc}")
            time.sleep(SYNC_INTERVAL_HOURS * 3600)

    threading.Thread(target=worker, daemon=True, name="law-sync").start()


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync law metadata and source content into Supabase.")
    parser.add_argument("--write", action="store_true", help="Write changes. Requires LAW_SYNC_WRITE_ENABLED=true.")
    parser.add_argument("--limit", type=int, default=None, help="Limit content fetches for quick tests.")
    args = parser.parse_args()

    results = run_sync(limit=args.limit, dry_run=not args.write)
    for result in results:
        suffix = f" | error={result.error}" if result.error else ""
        print(f"{result.status} | {result.law_id} | {result.title}{suffix}")


if __name__ == "__main__":
    main()


