# Compliance App MVP

Minimaler Prototyp fuer Informationssicherheit und Compliance.

## Features
- Gesetzesdaten inkl. Inkrafttretung
- Abgleich Gesetzesanforderung gegen interne Richtlinien
- Benachrichtigungs-Feed fuer Aenderungen
- Reporting offener Gaps mit Priorisierung
- Supabase REST API per published/anon key
- Lokaler SQLite-Fallback, wenn keine Supabase API-Variablen gesetzt sind
- Gesetzes-Sync fuer Volltext, Quellenpruefung und neue Watchlist-Gesetze

## Supabase API verbinden
Lege im Projekt eine Datei `.env` an und setze dort deine API-Werte:

```env
SUPABASE_URL=https://PROJECT_REF.supabase.co
SUPABASE_PUBLISHABLE_KEY=YOUR_PUBLISHABLE_OR_ANON_KEY
```

Den published/anon key findest du im Supabase Dashboard unter Project Settings > API. Die Tabellen muessen per RLS Policy lesbar sein, sonst liefert Supabase 401/403 oder leere Ergebnisse.

## Gesetzesinhalte speichern
Fuer Volltext-Snapshots lege in Supabase zuerst die Tabelle aus `supabase_law_sync_schema.sql` an. Danach kannst du den Sync trocken testen:

```powershell
python scripts\sync_laws.py --limit 3
```

Zum Schreiben brauchst du eine Server-seitige Schreibberechtigung. Empfohlen ist ein Service-Role-Key, der nur lokal/backendseitig in `.env` liegt:

```env
SUPABASE_WRITE_KEY=YOUR_SERVICE_ROLE_KEY
LAW_SYNC_WRITE_ENABLED=true
```

Dann schreibt der Sync mit:

```powershell
python scripts\sync_laws.py --write
```

## Automatische Pruefung
Der automatische Sync startet mit der FastAPI-App, wenn du ein Intervall setzt:

```env
LAW_SYNC_INTERVAL_HOURS=24
LAW_SYNC_WRITE_ENABLED=true
```

Mit `LAW_SYNC_WRITE_ENABLED=false` laeuft die Logik nur lesend/trocken. Die Watchlist fuer neue Gesetze liegt in `data/law_watchlist.json`.

Erwartete Tabellen fuer die App:
- `laws`
- optional `law_content`
- optional `gap_issue`
- optional `change_event`

## Start
```powershell
cd C:\Users\Tom\Documents\Gesetztesanalyse
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

## API-Docs
- http://127.0.0.1:8000/docs
