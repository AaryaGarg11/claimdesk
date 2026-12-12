# ClaimDesk

An AI-led motor-insurance claims product, built for the ACKO buildathon. A customer files a motor claim in a mobile flow; an ops team triages it from a desktop worklist. One backend, one database, two separate apps.

> **Level 1 is what ships today.** The rules engine is a documented seam, not an implementation: it returns `null` for money and no flags. "Estimated payout" therefore shows an em dash until Level 2 lands. Nothing is hardcoded to pass a test.

---

## Quick start

Requires Python 3.11+ and Node 18+.

```powershell
python scripts/setup.py
python scripts/dev.py
```

That is the whole boot. Two commands.

| Service | URL |
|---|---|
| Customer app | http://localhost:3000 |
| Ops app | http://localhost:3001 |
| API | http://localhost:8000/api/health |
| API docs (FastAPI) | http://localhost:8000/docs |

`Ctrl+C` stops all three, including the Node process trees.

**Seed a clean database at any time:**

```powershell
python scripts/seed.py
```

or, while running:

```powershell
curl -X POST http://localhost:8000/api/admin/reset -H "Content-Type: application/json" -d "{}"
```

Reset restores exactly the 12 policies, 11 garages and 13 seed claims, with their original IDs and statuses. It is idempotent.

---

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    C["Customer app<br/>React + Vite :3000"]
    O["Ops app<br/>React + Vite :3001"]
  end
  C -->|fetch JSON| A
  O -->|fetch JSON| A
  A["FastAPI backend :8000<br/>services.py · engine.py · sla.py"] --> D[("SQLite<br/>claimdesk.db · WAL")]
  A -->|outbox rows| D
  S["run_sla(now)<br/>pure seam"] -.-> A
```

- **One code path for filing.** The judges' `POST /api/claims` and the customer app's Submit button hit the same handler.
- **Preview writes nothing.** `POST /api/claims/preview` runs the same engine for the Review screen.
- **Business logic never reads the clock.** Routers pass `now` in; `timeutil.now_naive()` is the only wall-clock call.
- **The engine emits a decision object**, not a sentence: rule, conditions evaluated, facts, per-line arithmetic. The ops app renders it in the Decision tab.

### What is deliberately not here

No Docker, no migrations, no auth, no TypeScript, no CSS framework, no state library, no queues, no Postgres. Every port and path has a default so the app boots without configuration.

---

## What works (Level 1)

- Three services on their own ports, one shared SQLite database (WAL).
- 8-step mobile filing flow: policy lookup → type → incident → garage → documents → estimate (skippable) → **Review** → submit.
- Review calls the preview endpoint and shows the estimated-payout framing, missing documents, deductible and NCB risk. Theft shows IDV-based settlement and no parts table.
- Tracker survives refresh without login (claim id in `localStorage`), polls the API, shows status timeline, what we need, what happens next, and messages sent.
- Ops worklist with computed priority and a reason per row, above a filterable queue. Detail with policy/vehicle, documents (missing prominent), estimate editor, decision card, status history, audit trail, notes, outbox and SLA block.
- Every status change and note is audited with actor, reason and time. Rejections require a distinct confirm action before any message is sent.
- `POST /api/admin/reset` restores the seed; `scripts/smoke.py` proves file → queue → audit → reset.

### What Level 2 fills in

`backend/app/engine.py` has the input/output contract and the required-documents table (`B1`). `backend/app/sla.py` has `run_sla(db, now)` as a pure seam. `backend/app/services.py` is written as discrete tool-shaped functions (`get_policy`, `get_claim`, `calc_payout`, `get_flags`, `draft_customer_message`) so a Level 3 agent becomes wiring, not a rewrite.

---

## API

All request and response bodies are JSON. Times are IST, naive, ISO-8601 without a timezone suffix.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | liveness + row counts |
| POST | `/api/admin/reset` | restore seed exactly |
| POST | `/api/admin/run-sla` | `{"now": "..."}` → `{"actions": [...]}` |
| POST | `/api/claims` | file a claim (judges + customer app) |
| POST | `/api/claims/preview` | engine dry-run, writes nothing |
| GET | `/api/claims` | list + filters `status, flag, garage, type, search` |
| GET | `/api/claims/{id}` | full detail |
| PATCH | `/api/claims/{id}/status` | `{status, reason, actor}` |
| POST | `/api/claims/{id}/notes` | `{body, actor, is_internal}` |
| PUT | `/api/claims/{id}/estimate` | `{lines[], actor}` — does not auto-recalculate |
| POST | `/api/claims/{id}/recalculate` | record a fresh engine decision |
| POST | `/api/claims/{id}/confirm-rejection` | `{actor, reason}` → sends rejection |
| POST | `/api/claims/{id}/withdraw` | `{actor, reason}` → NCB preserved |
| GET | `/api/claims/{id}/outbox` | messages for a claim |
| GET | `/api/outbox` | whole outbox |
| GET | `/api/policies` | policies |
| GET | `/api/garages` | garages |
| GET | `/api/policies/lookup?policy_no=&reg_no=` | customer step 1 |

### Examples

**File a claim**

```powershell
curl -X POST http://localhost:8000/api/claims `
  -H "Content-Type: application/json" `
  -d '{"claim_id":"DEMO-1","policy_no":"MP-1001","claim_type":"accident","incident_date":"2026-12-11","garage_id":"G-01","description":"Rear bumper hit in a car park","declarations":{"driver_had_valid_licence":true,"alcohol_involved":false,"commercial_use":false,"cause":"collision"},"documents_submitted":["RC","DRIVING_LICENCE","PHOTOS"],"estimate":[{"item":"Rear bumper","part_type":"plastic","amount_inr":7000}]}'
```

```json
{
  "claim_id": "DEMO-1",
  "status": "SUBMITTED",
  "flags": [],
  "estimated_payable_inr": null,
  "customer_pays_inr": null,
  "missing_documents": ["REPAIR_ESTIMATE"],
  "notifications": ["ACK"]
}
```

This is the Level 1 behaviour: accepted, acknowledged, `null` money — never `0`.

**Preview (writes nothing)**

```powershell
curl -X POST http://localhost:8000/api/claims/preview -H "Content-Type: application/json" -d "{...same body...}"
```

**Change status**

```powershell
curl -X PATCH http://localhost:8000/api/claims/DEMO-1/status `
  -H "Content-Type: application/json" `
  -d '{"status":"MANUAL_REVIEW","reason":"estimate looks low","actor":"ops:Ritu"}'
```

**Add a note**

```powershell
curl -X POST http://localhost:8000/api/claims/DEMO-1/notes `
  -H "Content-Type: application/json" `
  -d '{"body":"Called the customer","actor":"ops:Ritu","is_internal":true}'
```

**Run the SLA job with an injected clock**

```powershell
curl -X POST http://localhost:8000/api/admin/run-sla `
  -H "Content-Type: application/json" `
  -d '{"now":"2026-12-12T18:00:00"}'
```

---

## Demo path (2 minutes)

1. Open `http://localhost:3000`. Use policy `MP-1001`, registration `KA05MH1234` (or press "Find my policy" with either filled).
2. Accident → date → pick a **cashless** garage → leave the estimate blank → Review. Note the wording: *estimated*, never a promise.
3. Submit. The tracker opens with status `Submitted` and the ACK in messages.
4. Open `http://localhost:3001`. The new claim sits in the queue; `CL-0116` (theft, `SENIOR_REVIEW`) tops the worklist.
5. Open your claim, add a note, change status to `MANUAL_REVIEW` with a reason. Refresh the customer tab — the timeline moves.
6. `python scripts/smoke.py` proves file → queue → audit → reset.

---

## Tests

```powershell
python scripts/smoke.py
python check_practice.py http://localhost:8000
```

`check_practice.py` grades the Level 2 rules engine. At Level 1 it is expected to score `0/7`: the engine is a stub. What matters today is that it **runs without error** and that every endpoint it touches responds.

---

## Layout

```
backend/app/
  main.py        routes, wiring, the one filing path
  services.py    tool-shaped service layer (Level 3 seam)
  engine.py      decision contract + B1 required docs (Level 2 seam)
  sla.py         run_sla(now) pure seam
  models.py      SQLAlchemy tables
  schemas.py     Pydantic contracts (written before ORM)
  seed.py        exact reset with original ids
  loaders.py     data/*.json + loud logging of unconsumed keys
customer/        React + Vite, mobile-first filing + tracker
ops/             React + Vite, worklist + queue + detail
scripts/         setup.py, dev.py, seed.py, smoke.py
data/            policies, garages, seed claims, practice kit
DECISIONS.md     every judgement call, timestamped
PRODUCT_NOTE.md  who this is for and the bet
BRIEF.md         the build brief this implements
```

---

## Level 3 (designed, not built)

One agent — a customer filing assistant or an ops reviewer copilot — acting only through the functions in `services.py`. Every call logged and visible, never approving money, never rejecting a claim. The service layer already has that shape; no schema change is needed.
