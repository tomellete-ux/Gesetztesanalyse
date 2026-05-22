import json
import os
import sqlite3
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "compliance.db"

load_dotenv(PROJECT_ROOT / ".env")

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_PUBLISHABLE_KEY = (
    os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
    or os.getenv("SUPABASE_ANON_KEY", "").strip()
)
HAS_SUPABASE_PLACEHOLDERS = any(
    placeholder in f"{SUPABASE_URL} {SUPABASE_PUBLISHABLE_KEY}"
    for placeholder in ("PROJECT_REF", "YOUR_PUBLISHABLE", "YOUR_", "eyJ...")
)
IS_SUPABASE = bool(SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY and not HAS_SUPABASE_PLACEHOLDERS)


def provider_name() -> str:
    return "supabase" if IS_SUPABASE else "sqlite"


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def fetch_all(query: str) -> list[dict]:
    if not IS_SUPABASE:
        init_db()
        seed_data()

    conn = get_connection()
    rows = conn.execute(query).fetchall()
    conn.close()
    return [dict(row) for row in rows]

def supabase_get(table: str, params: dict[str, str] | None = None) -> list[dict]:
    if not IS_SUPABASE:
        raise RuntimeError("Supabase is not configured. Set SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY.")

    query = f"?{urlencode(params or {})}" if params else ""
    request = Request(
        f"{SUPABASE_URL}/rest/v1/{table}{query}",
        headers={
            "apikey": SUPABASE_PUBLISHABLE_KEY,
            "Authorization": f"Bearer {SUPABASE_PUBLISHABLE_KEY}",
            "Accept": "application/json",
        },
    )

    try:
        with urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Supabase API returned HTTP {exc.code}: {body}") from exc
    except URLError as exc:
        raise RuntimeError(f"Supabase API connection failed: {exc.reason}") from exc


def supabase_get_optional(table: str, params: dict[str, str] | None = None) -> list[dict]:
    try:
        return supabase_get(table, params)
    except RuntimeError as exc:
        if "PGRST205" in str(exc):
            return []
        raise


def init_db() -> None:
    if IS_SUPABASE:
        return

    conn = get_connection()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS law (
            id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            short_name TEXT NOT NULL,
            industry_scope TEXT NOT NULL,
            status TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS law_version (
            id INTEGER PRIMARY KEY,
            law_id INTEGER NOT NULL,
            version_label TEXT NOT NULL,
            effective_date TEXT NOT NULL,
            publication_date TEXT NOT NULL,
            FOREIGN KEY(law_id) REFERENCES law(id)
        );

        CREATE TABLE IF NOT EXISTS law_requirement (
            id INTEGER PRIMARY KEY,
            law_version_id INTEGER NOT NULL,
            article_ref TEXT NOT NULL,
            requirement_text TEXT NOT NULL,
            control_domain TEXT NOT NULL,
            criticality TEXT NOT NULL,
            FOREIGN KEY(law_version_id) REFERENCES law_version(id)
        );

        CREATE TABLE IF NOT EXISTS internal_policy (
            id INTEGER PRIMARY KEY,
            policy_name TEXT NOT NULL,
            owner TEXT NOT NULL,
            version TEXT NOT NULL,
            effective_date TEXT NOT NULL,
            review_cycle TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS policy_clause (
            id INTEGER PRIMARY KEY,
            policy_id INTEGER NOT NULL,
            clause_ref TEXT NOT NULL,
            clause_text TEXT NOT NULL,
            control_domain TEXT NOT NULL,
            FOREIGN KEY(policy_id) REFERENCES internal_policy(id)
        );

        CREATE TABLE IF NOT EXISTS mapping (
            id INTEGER PRIMARY KEY,
            law_requirement_id INTEGER NOT NULL,
            policy_clause_id INTEGER,
            coverage_status TEXT NOT NULL,
            evidence_link TEXT,
            FOREIGN KEY(law_requirement_id) REFERENCES law_requirement(id),
            FOREIGN KEY(policy_clause_id) REFERENCES policy_clause(id)
        );

        CREATE TABLE IF NOT EXISTS gap_issue (
            id INTEGER PRIMARY KEY,
            mapping_id INTEGER NOT NULL,
            risk_score INTEGER NOT NULL,
            due_date TEXT NOT NULL,
            remediation_owner TEXT NOT NULL,
            status TEXT NOT NULL,
            FOREIGN KEY(mapping_id) REFERENCES mapping(id)
        );

        CREATE TABLE IF NOT EXISTS change_event (
            id INTEGER PRIMARY KEY,
            event_type TEXT NOT NULL,
            object_type TEXT NOT NULL,
            object_id INTEGER NOT NULL,
            detected_at TEXT NOT NULL,
            impact_level TEXT NOT NULL
        );
        """
    )
    conn.commit()
    conn.close()


def seed_data() -> None:
    if IS_SUPABASE:
        return

    conn = get_connection()
    count = conn.execute("SELECT COUNT(*) AS c FROM law").fetchone()["c"]
    if count > 0:
        conn.close()
        return

    conn.executescript(
        """
        INSERT INTO law (id, title, short_name, industry_scope, status) VALUES
        (1, 'Datenschutz-Grundverordnung', 'DSGVO', 'all', 'active'),
        (2, 'NIS2-Richtlinie', 'NIS2', 'critical-infra', 'active');

        INSERT INTO law_version (id, law_id, version_label, effective_date, publication_date) VALUES
        (1, 1, 'EU 2016/679', '2018-05-25', '2016-05-04'),
        (2, 2, 'EU 2022/2555', '2023-01-16', '2022-12-27');

        INSERT INTO law_requirement (id, law_version_id, article_ref, requirement_text, control_domain, criticality) VALUES
        (1, 1, 'Art. 32', 'Geeignete technische und organisatorische Massnahmen zum Schutz personenbezogener Daten', 'security-controls', 'high'),
        (2, 2, 'Art. 21', 'Risikomanagementmassnahmen fuer Netz- und Informationssysteme implementieren', 'risk-management', 'high');

        INSERT INTO internal_policy (id, policy_name, owner, version, effective_date, review_cycle) VALUES
        (1, 'Informationssicherheitsrichtlinie', 'CISO', '1.2', '2026-01-01', '12 months');

        INSERT INTO policy_clause (id, policy_id, clause_ref, clause_text, control_domain) VALUES
        (1, 1, 'SEC-4.1', 'Mehrfaktor-Authentifizierung und Zugriffskontrollen sind verbindlich', 'security-controls');

        INSERT INTO mapping (id, law_requirement_id, policy_clause_id, coverage_status, evidence_link) VALUES
        (1, 1, 1, 'partially_covered', 'sharepoint://evidence/mfa-rollout'),
        (2, 2, NULL, 'not_covered', NULL);

        INSERT INTO gap_issue (id, mapping_id, risk_score, due_date, remediation_owner, status) VALUES
        (1, 1, 70, '2026-06-30', 'IAM Lead', 'open'),
        (2, 2, 92, '2026-05-30', 'Risk Manager', 'open');

        INSERT INTO change_event (id, event_type, object_type, object_id, detected_at, impact_level) VALUES
        (1, 'law_update', 'law_version', 2, '2026-05-11T09:00:00Z', 'high'),
        (2, 'policy_update', 'internal_policy', 1, '2026-05-10T12:00:00Z', 'medium');
        """
    )
    conn.commit()
    conn.close()


def list_laws() -> list[dict]:
    if not IS_SUPABASE:
        return fetch_all(
            """
            SELECT l.id, l.title, lv.version_label, lv.effective_date, lv.publication_date
            FROM law l
            JOIN law_version lv ON lv.law_id = l.id
            ORDER BY lv.effective_date DESC
            """
        )

    laws = supabase_get(
        "laws",
        {
            "select": "id,name,shortdesc,category,categorylabel,relevance,inkrafttreten,scope,source,url",
            "order": "inkrafttreten.desc",
        },
    )
    return [
        {
            "id": law["id"],
            "title": law.get("name"),
            "short_description": law.get("shortdesc"),
            "category": law.get("categorylabel") or law.get("category"),
            "relevance": law.get("relevance"),
            "effective_date": law.get("inkrafttreten"),
            "scope": law.get("scope"),
            "source": law.get("source"),
            "url": law.get("url"),
        }
        for law in laws
    ]


def list_gaps() -> list[dict]:
    if not IS_SUPABASE:
        return fetch_all(
            """
            SELECT gi.id, gi.status, gi.risk_score, gi.due_date, gi.remediation_owner,
                   lr.article_ref, lr.requirement_text, ip.policy_name
            FROM gap_issue gi
            JOIN mapping m ON m.id = gi.mapping_id
            JOIN law_requirement lr ON lr.id = m.law_requirement_id
            LEFT JOIN policy_clause pc ON pc.id = m.policy_clause_id
            LEFT JOIN internal_policy ip ON ip.id = pc.policy_id
            ORDER BY gi.risk_score DESC, gi.due_date ASC
            """
        )

    gaps = supabase_get_optional(
        "gap_issue",
        {"select": "id,mapping_id,risk_score,due_date,remediation_owner,status", "order": "risk_score.desc,due_date.asc"},
    )
    mappings = supabase_get_optional("mapping", {"select": "id,law_requirement_id,policy_clause_id"})
    requirements = supabase_get_optional("law_requirement", {"select": "id,article_ref,requirement_text"})
    clauses = supabase_get_optional("policy_clause", {"select": "id,policy_id"})
    policies = supabase_get_optional("internal_policy", {"select": "id,policy_name"})

    mapping_by_id = {row["id"]: row for row in mappings}
    requirement_by_id = {row["id"]: row for row in requirements}
    clause_by_id = {row["id"]: row for row in clauses}
    policy_by_id = {row["id"]: row for row in policies}

    results = []
    for gap in gaps:
        mapping = mapping_by_id.get(gap["mapping_id"], {})
        requirement = requirement_by_id.get(mapping.get("law_requirement_id"), {})
        clause = clause_by_id.get(mapping.get("policy_clause_id"), {})
        policy = policy_by_id.get(clause.get("policy_id"), {})
        results.append(
            {
                "id": gap["id"],
                "status": gap["status"],
                "risk_score": gap["risk_score"],
                "due_date": gap["due_date"],
                "remediation_owner": gap["remediation_owner"],
                "article_ref": requirement.get("article_ref"),
                "requirement_text": requirement.get("requirement_text"),
                "policy_name": policy.get("policy_name"),
            }
        )
    return results


def priority_report() -> dict:
    rows = []
    for gap in list_gaps():
        risk_score = gap["risk_score"]
        if risk_score >= 85:
            priority = "P1"
        elif risk_score >= 60:
            priority = "P2"
        else:
            priority = "P3"
        rows.append({"id": gap["id"], "risk_score": risk_score, "status": gap["status"], "priority": priority})

    summary = {"P1": 0, "P2": 0, "P3": 0}
    for row in rows:
        summary[row["priority"]] += 1

    return {"summary": summary, "items": rows}


def list_notifications() -> list[dict]:
    if not IS_SUPABASE:
        return fetch_all(
            """
            SELECT id, event_type, object_type, object_id, detected_at, impact_level
            FROM change_event
            ORDER BY detected_at DESC
            """
        )

    return supabase_get_optional(
        "change_event",
        {"select": "id,event_type,object_type,object_id,detected_at,impact_level", "order": "detected_at.desc"},
    )





