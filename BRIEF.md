# ClaimDesk — build brief v1 (Level 1 only)

Repo: `E:\Claimdesk\claimdesk`. Read `DECISIONS.md`, `PRODUCT_NOTE.md` and every file in `data/` before writing anything.

## 0. How to reply

Produce a written plan and **STOP**. No code in this reply.

The plan must contain:

- (a) the exact folder tree you will create
- (b) every DB table and column with types
- (c) the screen map for both apps, screen by screen
- (d) every endpoint with method, path, request and response shape
- (e) the order you will build in, and what you will check after each step

## 1. Context

ClaimDesk is a car-insurance claims product for a one-day buildathon. Synthetic data. Treat today as 12 Dec 2026. Individual work.

A customer files a motor own-damage claim; an ops team triages it. Today's pain: customers fill long forms, don't know which documents to send, chase updates by phone, and discover late that the payout is smaller than they expected. Ops triage by hand, chase documents by hand, and small claims queue behind complex ones.

Three levels exist. **Build Level 1 only.**

- L2 = deterministic rules engine (documents, depreciation, payout, flags, triage R1–R8, notifications, SLA job).
- L3 = one AI agent acting only through our tools, with human approval.

Leave seams; see sections 8 and 9.

## 2. Non-negotiable

- **Three separate services**: customer app `:3000`, ops app `:3001`, backend `:8000`. Ports from env, those defaults, documented in the README.
- **One SQLite database** shared by both apps. Never a DB per app.
- Never one app with a "customer / ops" toggle. Two separate apps.
- Boots from a clean clone in **≤ 3 commands**. Root setup command (install + seed) and a root dev command (start all three).
- Data survives a restart.
- `POST /api/admin/reset` restores exactly the seed data, preserving original IDs, and is safe to call while the scheduler runs.
- The app must boot and work with **no LLM key present**. No LLM calls in L1 or L2.
- No secrets in the repo. `.env` gitignored, `.env.example` committed.
- Timestamps: IST, naive, ISO-8601, no timezone suffix.
- Never read the clock inside business logic; pass time in.

## 3. Tech — and what not to add

Backend: FastAPI + Pydantic + SQLAlchemy on SQLite (WAL, single writer), one uvicorn worker, no `--reload` while the scheduler runs. CORS for `:3000` and `:3001`. Pydantic schemas contract-first, before ORM models.

Frontend: React + Vite, two separate projects. Plain fetch + local state.

**Do not add:** Docker, docker-compose, Alembic/migrations, auth/login/JWT, TypeScript, a test framework beyond one smoke script, CI, linting setup, CSS frameworks or design systems, a component library, i18n, dark mode, state management, API versioning, microservices, queues, Postgres, an event bus, or any file not needed for the demo. If you think one is required, ask first.

## 4. Data and seeding (files already exist)

`data/policies.json`, `data/garages.json`, `data/seed_claims.json`, `data/practice_claims.json`, `data/practice_expected.json`.
`check_practice.py` sits at the repo root and **will** grade us.

Read all of them first. **Never hardcode a value from any of them.**

`policies.json` is an **object**: `{"today": "...", "policies": [...]}`. Each policy: `policy_no`, `holder_first_name`, `city`, `vehicle{make_model, reg_no, first_registration_date}`, `idv_inr`, `start_date`, `end_date`, `zero_dep_addon`, `ncb_percent`, `base_od_premium_inr`.

`garages.json` is an **object**: `{"garages": [...]}`. Each: `garage_id`, `name`, `city`, `network`.

Claims files are `{"claims": [...]}`. Each claim: `claim_id`, `policy_no`, `claim_type`, `incident_date`, `reported_at`, `garage_id`, `description`, `declarations{driver_had_valid_licence, alcohol_involved, commercial_use, cause}`, `documents_submitted[]`, `estimate[{item, part_type, amount_inr}]`.

Seed claims additionally carry: `status`, `status_updated_at`, `reminders_sent`, `last_reminder_at`, `approved_amount_inr`.

Rules:

- Key names are `reg_no` and `garage_id`. Never rename them anywhere.
- Unwrap the `policies` and `garages` arrays; ignore the top-level `today`.
- Exclusions come from `declarations` (`cause` can be `"mechanical_breakdown"`; `driver_had_valid_licence` can be false). Do not invent an exclusion field.
- `documents_submitted` values: `RC`, `DRIVING_LICENCE`, `REPAIR_ESTIMATE`, `PHOTOS`, `FIR`, `BOTH_KEYS`.
- `part_type` includes `"total"` for theft. Never crash on an unknown `part_type`.
- Seeded claims are **not** re-triaged; reset restores their status as-is.
- `estimated_payable_inr` is NULL for seeded claims. Render null as an em dash, never `0`.
- Resolve the data path from the repo root, not the current directory.
- Log any JSON key the loader does not consume, so a schema mismatch is loud.

### 4b. What `check_practice.py` enforces

- It calls `POST /api/admin/reset`, then `POST /api/claims`, once per practice claim, and compares only: `status`, `flags`, `estimated_payable_inr`, `missing_documents`, `notifications`.
- `estimated_payable_inr` tolerance is **±1 rupee**.
- `flags` and `missing_documents` are compared as unordered sets.
- `notifications` is an **ordered** list. ACK is always first: `["ACK","APPROVED"]`, `["ACK","DOCS_MISSING"]`, `["ACK","NCB_ADVISORY"]`, or `["ACK"]` alone for manual review and for a rejection recommendation.
- `POST /api/claims` must accept a `claim_id` supplied in the payload and echo it back. Generate `CL-xxxx` (after the highest seeded id) only when absent.
- After the claims it calls `POST /api/admin/run-sla` with `{"now": "2026-12-12T18:00:00"}` and expects JSON with an `actions` array. It must never 500, including on a fresh seed.
- Also return `customer_pays_inr` = gross estimate minus `estimated_payable_inr`.

## 5. Locked product decisions

1. **The bet**: the engine runs at the customer's REVIEW step before submit, so the customer sees a quoted outcome before committing. Expose a preview endpoint that runs the engine **without writing**. At L1 it returns honest placeholders, but the screen and the seam exist now.
2. **Wording law**: "estimated payout" everywhere until status is `FAST_TRACK_APPROVED` or `APPROVED`. Never "you get", never a promised amount.
3. **Estimate-less filing is allowed.** Filing without one succeeds and lands the claim in `DOCS_PENDING` with `REPAIR_ESTIMATE` missing. Ops or the garage adds lines later.
4. **Theft is a separate path.** No estimate lines, no depreciation, no line-by-line screen. Payout is IDV minus the deductible.
5. **NCB advisory is a decision, not a notice.** Show payout now vs discount lost at renewal, say which is better, let them choose. Declining sets `WITHDRAWN`, preserves the NCB, and is visible to ops. One-way, but confirm first.
6. Every change is audited: who (customer / ops:<name> / engine), what, when, why. An ops override must look different from an engine decision. Never silently overwrite the engine's earlier decision.
7. Ops gets a **worklist** above the queue. Computed priority: SLA breach > `SENIOR_REVIEW` > `MANUAL_REVIEW` > `CUSTOMER_CONFIRMATION_PENDING` > `DOCS_PENDING` > approvals, tie-broken by age in current status, oldest first. Each row shows why it is ranked there.
8. **Rejections are never auto-sent.** Rejecting needs a distinct ops confirm action (status change + audit entry + reason), only then a notification. Until then the customer sees a neutral "we're checking something" state, never "rejected" and never silence.
9. Ops can see the outbox (what was sent, which template, when) and each claim's SLA state (reminders sent, next due, auto-close date).
10. The engine emits a **decision object**, never a sentence: winning rule, every condition evaluated with its values, the facts used (IDV, gross, payout, vehicle age in months, network garage, NCB at stake), and the arithmetic per line. Ops renders it verbose; customer gets a plain version.
11. Full status enum now: `SUBMITTED`, `DOCS_PENDING`, `CUSTOMER_CONFIRMATION_PENDING`, `FAST_TRACK_APPROVED`, `APPROVED`, `SETTLED`, `MANUAL_REVIEW`, `SENIOR_REVIEW`, `REJECT_RECOMMENDED`, `REJECTED`, `AUTO_CLOSED`, `WITHDRAWN`.
12. Flags live in their own table (`claim_flags`), never a JSON blob.

## 6. Level 1 scope

### Tables (minimum)

`policies`, `garages`, `claims`, `estimate_lines`, `claim_documents`, `claim_flags`, `claim_notes`, `status_history`, `notifications`.

`claims` carries: `id`, `claim_id`, `policy_id`, `claim_type`, `incident_date`, `reported_at`, `description`, `garage_id`, `status`, `status_updated_at`, `created_at`, `updated_at`, `estimated_payable_inr` (NULLABLE), `customer_pays_inr`, `reminders_sent`, `last_reminder_at`, plus the decision fields L2 will fill.

Every state change writes `status_history`. Every note writes `claim_notes` + audit.

### Endpoints

Contract endpoints (field names frozen):

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/admin/reset` | `{}` | resets to seed |
| POST | `/api/claims` | claim | `{claim_id, status, flags[], estimated_payable_inr, missing_documents[], notifications[]}` |
| POST | `/api/admin/run-sla` | `{"now": "..."}` | `{"actions":[{claim_id, action}]}` |

`POST /api/claims` is **both** the judges' endpoint and the customer app's submit. One code path, never two.

Additional endpoints:

- `POST /api/claims/preview` — engine dry-run, writes nothing
- `GET /api/claims` — list + filters (status, flag, garage, type, search by claim id / policy / registration)
- `GET /api/claims/{id}` — full detail
- `PATCH /api/claims/{id}/status` — `{status, reason, actor}`
- `POST /api/claims/{id}/notes`
- `PUT /api/claims/{id}/estimate` — replace/add lines, requires explicit recalc
- `POST /api/claims/{id}/recalculate`
- `POST /api/claims/{id}/confirm-rejection`
- `POST /api/claims/{id}/withdraw`
- `GET /api/claims/{id}/outbox`
- `GET /api/outbox`
- `GET /api/policies`, `GET /api/garages`

At L1 the engine is a stub: status `SUBMITTED`, `flags []`, `missing_documents []`, `estimated_payable_inr` null, `notifications []`. Return null as null, never `0`.

### Customer app `:3000` — mobile-first

One question per screen, back always available, progress visible:

1. identify policy (policy no + registration; helpful error on no match)
2. claim type (accident / theft / flood / glass)
3. incident date + description
4. garage (network marked cashless, others reimbursement)
5. documents held, per document, with "send later" on each
6. estimate lines, skippable: "I don't have an estimate yet"
7. **REVIEW — the bet**: estimated payout, per-line depreciation, documents still needed, next step, and what it costs them (deductible, NCB at risk)
8. submit → tracker

Tracker: status timeline, what's happening, what we need from you, what happens next, and messages sent. Survives refresh without login. Handles: no claims yet, held for review, withdrawn, error state. **Theft shows no parts breakdown.**

### Ops app `:3001` — dense, desktop-first

Worklist panel, then the queue in computed priority order, filters (status, flags, garage, type) and search.

Detail: customer, policy, vehicle, documents (missing prominent), estimate lines, decision card, status history, audit trail, notes, outbox, SLA block.

Actions: add note, change status with reason, edit estimate lines, recalculate, confirm or reject a recommended rejection.

### Root

`README.md` (run steps, Mermaid architecture diagram, API docs with one example per endpoint, Level 3 option intended), `.env.example`, root setup and dev scripts, `scripts/smoke.py` (files a claim, asserts it appears in the queue, asserts reset clears it), `.gitignore`, `DECISIONS.md`, `PRODUCT_NOTE.md`.

## 7. Level 1 is done when

- [ ] Three services on their own ports via the documented commands.
- [ ] A claim filed at `:3000` appears in the ops worklist and queue.
- [ ] An ops status change or note appears on the customer's timeline.
- [ ] A refresh loses nothing.
- [ ] Data survives a restart.
- [ ] `POST /api/admin/reset` restores exactly the seed.
- [ ] `scripts/smoke.py` passes.
- [ ] README complete enough that someone else can run it from it alone.
- [ ] Empty, error and loading states, and mobile width, handled.

## 8. Level 2 — design for, do not build

Document requirements per claim type; depreciation by part type with a metal-by-vehicle-age table; zero-depreciation add-on capped at 2 approved claims per policy year; ₹1,000 deductible; IDV cap; theft = IDV − 1000; flags `EARLY_CLAIM`, `LATE_INTIMATION`, `DUPLICATE_SUSPECTED`, `TOTAL_LOSS_CANDIDATE`, `HIGH_VALUE`, `ZERO_DEP_EXHAUSTED`, `NCB_ADVISORY`; triage R1–R8 first-match-wins; notifications to the outbox; SLA job with reminders, auto-close and breach alerts, on a schedule **and** on demand with an injected `now`.

Seams: engine module with a documented input/output contract, `run_sla(now)` as a pure function, a notification writer that always writes to the outbox, and pricing separate from the engine. **Do not implement any of it now. Do not guess at rules; I will paste them.**

## 9. Level 3 — design for, do not build

One agent (customer filing assistant **or** ops reviewer copilot), only after my PO approves. Acts only through service-layer tools, never touches the DB, every tool call logged and visible, never approves money or rejects a claim. Write the service layer now as discrete tool-shaped functions (`get_policy`, `get_claim`, `calc_payout`, `get_flags`, `draft_customer_message`) so this becomes wiring.

## 10. Working agreement

- Explain before implementing. Small commits with real messages; history is graded. No "wip", no "fix", no giant commits.
- Never invent a rule or an assumption silently. If ambiguous, pick the defensible option, implement it, add a timestamped line to `DECISIONS.md`, and tell me in one line.
- Never hardcode an answer for any test claim.
- Every engine decision explainable in one sentence with the numbers.
- Build order: schema + seed + reset → endpoints → ops app → customer app → polish → smoke → README.
- **Stop and show me at the end of each step. Do not run ahead.**
- If you are about to change a locked decision in section 5, stop and ask.

## 11. First deliverable

The plan from section 0. Nothing else.
