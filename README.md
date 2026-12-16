# AgencyPilot AI — internal MVP

Watches your Meta (Facebook/Instagram) lead ads every day, tells you what to change and why,
and makes the change safely when a person clicks **Approve**.

> **AI suggests → the rulebook decides → the Safety Gateway executes.**
> Numbers are always calculated by code. The AI (OpenAI) only writes explanations.
> Nothing changes on Meta without a human approval in this MVP.

## The agents

| # | Agent | Runs | Does | AI? |
|---|---|---|---|---|
| 1 | Data Sync | hourly | Pulls campaigns, ad sets, ads, daily spend/clicks/leads from Meta | no |
| 2 | Lead Capture | on each lead (webhook) | Fetches the lead, encrypts it, links it to the exact ad, alerts sales | no |
| 3 | Performance Monitor | every 3 h | CPL/CTR/frequency vs target and vs previous period → findings | no (rules) |
| 4 | Lead Quality | on each lead + daily | Flags fake/duplicate/test leads; cost per **qualified** lead from sales feedback | no |
| 5 | Optimization | after monitor | Ranked pause / budget-cut / scale / advice recommendations with evidence | rules |
| 6 | Reporting | daily 08:00 | Plain-English summary from verified numbers | **OpenAI** |
| 🔒 | Safety Gateway | on Approve | Re-checks everything, executes on Meta, reads back, audits | no |

What makes it smarter than Meta's built-in "pause if CPL > X" rules:

- It won't judge an ad set on too little data. A handful of bad leads in a small sample is not
  enough to act (statistical lower bound).
- It leaves ad sets in Meta's **learning phase** alone.
- It compares each ad set with its **own previous period**, not just a fixed number.
- It judges ads on **qualified** leads, not just lead count.
- It **suggests a likely cause**. For example, fatigue gets advice to refresh the creative
  instead of a budget cut, and clicks without leads point to a form or offer problem.
- It **ranks** recommendations by money saved or gained, within a daily action quota.

## Quick start (no Meta account needed)

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt

# 1) See the whole flow on the built-in Meta simulator
python -m app.scripts.demo

# 2) Run the tests (57 safety/behaviour tests; they never call a real AI or Meta API)
python -m pytest
```

See the dashboard on the demo data (two terminals):

```powershell
# terminal 1 - API on the demo database, AI off
cd backend
$env:DATABASE_URL="sqlite:///./demo.db"; $env:LLM_ENABLED="false"; uvicorn app.main:app
# macOS/Linux: DATABASE_URL=sqlite:///./demo.db LLM_ENABLED=false uvicorn app.main:app

# terminal 2 - dashboard
cd frontend
npm install
npm run dev                        # http://localhost:3000  ·  owner@example.com / demo-password-123
```

Run the API yourself:

```bash
copy .env.example .env             # macOS/Linux: cp .env.example .env
python -m app.scripts.genkey       # paste the 3 values into .env
alembic upgrade head               # create the database tables
uvicorn app.main:app --reload      # API + interactive docs at http://localhost:8000/docs
python -m app.worker               # (second terminal) scheduler: sync, agents, daily reports
```

First run: open the dashboard and choose **Set up your agency** (or `POST /api/v1/auth/bootstrap`).
It creates your organisation (agency #1) and the owner login, and is disabled once an agency exists.

**AI summaries (OpenAI):** set `OPENAI_API_KEY` in `backend/.env`. Model `OPENAI_MODEL`
(default `gpt-6.3-astra`, reasoning effort `low`). Cost guards:
- AI is used for one thing only: the daily summary, about 1 call per client per day (~800 tokens).
- Same client, same day, same numbers -> the earlier text is reused, no new call.
- Hard cap `LLM_MAX_CALLS_PER_DAY` (default 20) across all clients; above it the template is used.
- `LLM_MASK_NAMES=true`: client, campaign and ad set names are sent as codes (CLIENT_01, ADSET_03)
  and swapped back afterwards. Lead names, phones and emails are never sent.
- Without a key, or on any AI error, reports use a plain template and everything else works the same.
- `LLM_PROVIDER=anthropic` switches to Claude (`ANTHROPIC_API_KEY`) with no other change.

**Docker (PostgreSQL + API + worker + dashboard):** `docker compose up --build` from the repo root,
after creating `backend/.env`. Dashboard on port 3000, API on 8000.

## Going live with Meta

Follow [docs/META_SETUP_CHECKLIST.md](docs/META_SETUP_CHECKLIST.md). Then set `META_MODE=live`.

## Safety checks on every approval

Agency kill switch · client kill switch · action allowed by client policy · ad set still belongs to
this client · Meta connection active · live state read from Meta · not in learning phase · not changed
since analysis · budget change within ±limits · minimum daily budget · account-wide daily spend cap ·
24h cooldown per ad set · daily action quota. Every result is written to `executions` and `audit_logs`.
Meta timeouts are reconciled by reading the live state: never blindly retried.

## The dashboard

Desktop web app (Next.js) for the team. Pages:

| Page | For | What it does |
|---|---|---|
| Overview | everyone | All clients: spend, leads, CPL vs target, cost per qualified lead, what is waiting |
| Approvals | owner, admin, media buyer | Suggestions with evidence; Approve runs the Safety Gateway and shows every check |
| Client | everyone | KPIs vs previous period (7/14/30 days), ad set table with findings, daily summary, "Run agents now" |
| Rules | owner, admin | The client's policy as a form (targets, data thresholds, budget limits, safety switches) |
| Leads | sales and approvers | Mark leads (contacted, qualified, junk, converted); contact details masked until "Show contact" (audited) |
| Activity | everyone (audit log: admins) | Changes made on Meta, agent runs, audit log |
| Settings | owner, admin | Emergency stop, Meta connection, ad account -> client mapping, clients, team |

How it is built to scale later:
- **Backend-for-frontend:** the browser only talks to the dashboard server. The API token sits in an
  httpOnly cookie and every page and button calls the FastAPI backend server-side, so the backend's
  tenant, role and Safety Gateway checks always apply. The same API can serve a mobile app later.
- **No business logic in the UI:** numbers, findings and permissions all come from the backend.
- **Multi-tenant ready:** every request carries the user's agency; adding outside agencies is a
  signup and billing screen, not a redesign.
- Pages stream live data behind a fast static shell (Next.js Cache Components). Nothing is cached:
  approvals and leads are always current.

## Project layout

```
backend/app/
  core/        config, database, auth, encryption, audit
  meta/        Graph API client, fake simulator, webhook verification
  policy/      client rulebook (validated, versioned)
  agents/      sync, lead_capture, lead_quality, metrics, monitor, optimizer, reporting, pipeline
  gateway/     Safety Gateway (the only code that writes to Meta)
  api/v1/      REST endpoints
  worker.py    scheduler
frontend/src/
  app/(dash)/  dashboard pages (overview, approvals, clients, leads, activity, settings)
  app/actions.ts  every button/form -> backend call (server-side, with the user's token)
  lib/api.ts   server-only API client
docs/          Meta setup checklist
```

## API overview

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/bootstrap`, `POST /auth/login`, `GET /auth/me`, `POST/GET /auth/users` |
| Clients | `GET/POST /clients`, `GET/PATCH /clients/{id}` |
| Meta | `POST/GET /meta/connections`, `POST /meta/connections/{id}/discover`, `DELETE /meta/connections/{id}`, `GET /meta/ad-accounts`, `POST /meta/ad-accounts/{id}/link`, `POST /meta/sync` |
| Webhook | `GET/POST /webhooks/meta` |
| Performance | `GET /dashboard`, `GET /clients/{id}/performance?days=7` |
| Leads | `GET /clients/{id}/leads`, `GET /leads/{id}?reveal=true`, `PATCH /leads/{id}` |
| Policy | `GET/PUT /clients/{id}/policy` |
| Recommendations | `GET /recommendations`, `POST /recommendations/{id}/approve`, `POST /recommendations/{id}/reject` |
| Agents | `POST /agents/run/{client_id}`, `GET /agents/runs`, `POST/GET /clients/{id}/reports` |
| Audit | `GET /executions`, `GET /audit`, `POST /agency/kill-switch` |

All under `/api/v1`. Roles: owner, admin, media_buyer (can approve), analyst (read only), sales (leads).

## Known limits of this MVP

- Ads in **campaign-budget (CBO)** campaigns: pause works, but budget changes are given as advice only.
- Insights are pulled synchronously. Very large accounts will need Meta's async insights jobs.
- Frequency over a window is approximated from daily values.
- Encryption uses one key from `.env`. Switch to KMS envelope encryption before onboarding other agencies.
- PostgreSQL row-level security, OAuth onboarding for outside agencies, billing: SaaS phase.

## Next steps

1. Connect your real Meta accounts (checklist above) and compare synced numbers with Ads Manager.
2. Deploy on one server with HTTPS (Meta needs a public HTTPS webhook URL).
3. Run 4–8 weeks with approvals. Track the acceptance rate before considering autonomy.
