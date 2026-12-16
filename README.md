# AgencyPilot AI — internal MVP

Watches your Meta (Facebook/Instagram) lead ads every day, tells you what to change and why,
and makes the change safely when a person clicks **Approve**.

> **Rules and AI suggest → a person approves → the Safety Gateway executes.**
> Numbers are always calculated by code. The AI (OpenAI) writes summaries and, as the
> Investigator agent, works out *why* an ad set is in trouble, using read-only tools.
> Nothing changes on Meta without a human approval in this MVP.

## The agents

| # | Agent | Runs | Does | AI? |
|---|---|---|---|---|
| 1 | Data Sync | hourly | Pulls campaigns, ad sets, ads, daily spend/clicks/leads from Meta (per ad set, per ad and per region) | no |
| 2 | Lead Capture | on each lead (webhook) | Fetches the lead, encrypts it, links it to the exact ad, alerts sales | no |
| 3 | Performance Monitor | every 3 h | CPL/CTR/frequency vs target and vs previous period, and weak regions inside an ad set → findings | no (rules) |
| 4 | Lead Quality | on each lead + daily | Flags fake/duplicate/test leads; cost per **qualified** lead from sales feedback | no |
| 5 | Optimization | after monitor | Ranked pause / budget-cut / scale / advice recommendations with evidence | rules |
| 6 | Reporting | daily 08:00 | Plain-English summary from verified numbers | **OpenAI** (one call) |
| 7 | **Investigator** | after the 3-hourly check, or "Ask AI why" | Finds the root cause of a flagged ad set and suggests the least drastic fix | **OpenAI agent** |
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
- It finds a **location that wastes money inside a healthy-looking ad set** (see below).

### Locations

Two independent signals, shown side by side on the client page:

- **Where the money went:** Meta's `region` breakdown, synced daily per ad set into `geo_insights`. Meta
  *estimates* the region from where people were, so it guides rather than proves.
- **Where leads say they are:** the city typed in the lead form (normalised, e.g. Gurugram → Gurgaon),
  with the sales team's qualified/junk verdicts per city. Stored as a plain `city` column so it can be
  counted without decrypting leads; contact details stay encrypted.

A region is flagged (`location_underperforming`) only when all of these hold: the ad set delivers in two
or more regions and Meta's region numbers cover at least 80% of its leads; at least
`locations.min_spend_per_location` (₹1,000) was spent there; its CPL is at least
`locations.cpl_ratio_to_flag` (1.8×) the rest of the same ad set and above the target CPL; a Poisson
test says the gap is too big to be luck (5%); it is not "Unknown" and not in
`locations.protected_locations`. The result is advice ("Exclude Karnataka from 'Mumbai - Broad'") with
the money wasted per day. AgencyPilot cannot edit targeting yet, so a person makes the change in Ads Manager.

### The Investigator agent (a real AI agent)

Agents 1–6 follow fixed steps. The Investigator decides its own steps: given a flagged ad set, the AI
chooses which read-only tool to use next, reads the result and decides what to check after that,
until it can explain the problem. Then it submits a diagnosis (root cause, confidence, evidence with
numbers, suggested fix).

| Tool (read-only) | What the AI sees |
|---|---|
| `get_daily_trend` | Day-by-day spend, leads, CPL, click rate, frequency |
| `get_ad_breakdown` | Each ad in the ad set, current vs previous window, lead quality per ad |
| `compare_adsets` | All ad sets of the client side by side (account-wide problem or local?) |
| `get_lead_quality` | Sales review status and junk flags (no contact details) |
| `get_change_history` | Changes made through AgencyPilot with before/after results; rejected suggestions and why |
| `get_targeting` | Audience summary (locations, ages, audiences) |
| `get_location_breakdown` | Spend, leads and CPL per region vs the rest of the ad set (with the "clearly worse" flag and its chance of being luck), previous window, targeted regions, lead-form cities with sales verdicts; or client-wide |

Safety and cost:
- **Read-only.** It has no Meta access and never sees tokens. Its suggestion becomes a normal
  recommendation: budget changes are clamped to the client's rules by code, a person approves, and
  the Safety Gateway re-checks everything. "Pause one ad", creative fixes and "exclude a location"
  become advice. A location is only proposed if the ad set really delivers there and it is not protected.
- **Codes, not names or ids.** The AI sees ADSET_02 / AD_03, which resolve only inside the one client
  being investigated. Real names are restored for people afterwards (`LLM_MASK_NAMES`). Region names and
  lead-form city counts are sent, because the AI needs them to reason about locations.
- **Caps:** `INVESTIGATOR_MAX_PER_DAY` (default 5, all clients, automatic + manual),
  `INVESTIGATOR_MAX_STEPS` (6 AI rounds; the last one must answer), `INVESTIGATOR_MAX_INPUT_TOKENS`
  (60k), a 24-hour cooldown per ad set for automatic runs, at most 2 automatic runs per client per cycle.
  `INVESTIGATOR_AUTO=false` keeps it manual-only.
- **Measured cost:** a real run on the demo data used 3 AI calls, 7,001 input tokens (3,128 cached)
  and 348 output tokens: about **$0.05** at gpt-6.3-astra list prices. A real location run ("Mumbai -
  Broad") used 2 calls, 4,446 input (1,135 cached) and 340 output tokens: about $0.04. The cap of 5 a
  day means at most about $7 a month.
- Every run is stored with its full step-by-step trace, shown on the dashboard.
- Try it without spending anything: `python -m app.scripts.investigate "Gurgaon - Video 1" --dry-run`
  (with `DATABASE_URL=sqlite:///./demo.db`) prints exactly what the AI would receive. Without
  `--dry-run` it runs one real investigation.

## Quick start (no Meta account needed)

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt

# 1) See the whole flow on the built-in Meta simulator
python -m app.scripts.demo

# 2) Run the tests (102 safety/behaviour tests; they never call a real AI or Meta API)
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

**AI (OpenAI):** set `OPENAI_API_KEY` in `backend/.env`. Model `OPENAI_MODEL`
(default `gpt-6.3-astra`, reasoning effort `low`). AI is used for two things: the daily summary and
the Investigator agent (its own caps are listed above). Cost guards for summaries:
- About 1 call per client per day (~800 tokens).
- Same client, same day, same numbers -> the earlier text is reused, no new call.
- Hard cap `LLM_MAX_CALLS_PER_DAY` (default 20) across all clients; above it the template is used.
- `LLM_MASK_NAMES=true`: client, campaign and ad set names are sent as codes (CLIENT_01, ADSET_03)
  and swapped back afterwards. Lead names, phones and emails are never sent.
- Without a key, or on any AI error, reports use a plain template and everything else works the same.
- `LLM_PROVIDER=anthropic` switches the summaries to Claude (`ANTHROPIC_API_KEY`). The Investigator
  agent currently needs OpenAI.

**Docker (PostgreSQL + API + worker + dashboard):** `docker compose up --build` from the repo root,
after creating `backend/.env`. Dashboard on port 3000; the API on 8000 is reachable only from the
same machine (for the HTTPS proxy), and the database isn't published at all.

**Docker sandbox (safe to try anything):** the whole stack on the Meta simulator with no secrets:
it never reads `backend/.env`, AI is off, and the API, worker and database have no internet access,
so nothing can reach OpenAI or Meta.

```bash
docker compose -f docker-compose.sandbox.yml up --build -d                            # start
docker compose -f docker-compose.sandbox.yml run --rm api python -m app.scripts.demo  # demo data (once)
# dashboard: http://localhost:3100   login owner@example.com / demo-password-123
docker compose -f docker-compose.sandbox.yml run --rm tests                           # all tests on PostgreSQL
docker compose -f docker-compose.sandbox.yml down -v                                  # stop and wipe
```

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
| Approvals | owner, admin, media buyer | Suggestions with evidence and the AI diagnosis (flagged when the AI suggests a different fix); Approve runs the Safety Gateway and shows every check |
| AI investigations | everyone | Every investigation; open one to see the diagnosis, evidence, and each step the agent chose with the data it saw |
| Client | everyone | KPIs vs previous period (7/14/30 days), ad set table with findings and AI diagnosis, "Ask AI why" on problem ad sets, locations (Meta regions and lead-form cities), daily summary, "Run agents now" |
| Rules | owner, admin | The client's policy as a form (targets, data thresholds, budget limits, location checks, safety switches) |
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
  agents/      sync, lead_capture, lead_quality, metrics, monitor, optimizer, reporting, investigator, pipeline
  llm/         OpenAI / Claude text writer, tool-using agent loop (openai_agent.py)
  gateway/     Safety Gateway (the only code that writes to Meta)
  api/v1/      REST endpoints
  worker.py    scheduler
frontend/src/
  app/(dash)/  dashboard pages (overview, approvals, investigations, clients, leads, activity, settings)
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
| Performance | `GET /dashboard`, `GET /clients/{id}/performance?days=7` (includes `locations` and `lead_cities`) |
| Leads | `GET /clients/{id}/leads`, `GET /leads/{id}?reveal=true`, `PATCH /leads/{id}` |
| Policy | `GET/PUT /clients/{id}/policy` |
| Recommendations | `GET /recommendations`, `POST /recommendations/{id}/approve`, `POST /recommendations/{id}/reject` |
| Agents | `POST /agents/run/{client_id}`, `GET /agents/runs`, `POST/GET /clients/{id}/reports` |
| Investigator | `POST /clients/{id}/adsets/{adset_id}/investigate`, `GET /investigations`, `GET /investigations/{id}`, `GET /investigations/status` |
| Audit | `GET /executions`, `GET /audit`, `POST /agency/kill-switch` |

All under `/api/v1`. Roles: owner, admin, media_buyer (can approve), analyst (read only), sales (leads).

## Known limits of this MVP

- Ads in **campaign-budget (CBO)** campaigns: pause works, but budget changes are given as advice only.
- Insights are pulled synchronously. Very large accounts will need Meta's async insights jobs.
- Frequency over a window is approximated from daily values.
- The Investigator can suggest pausing one ad, but the gateway only changes ad sets, so that stays advice.
- The Investigator only knows changes made through AgencyPilot, not edits made directly in Ads Manager.
- **Locations are untested on a real account.** Check which metrics Meta returns with `breakdowns=region`
  for lead ads: if lead counts are missing, the location rule stays quiet (80% coverage check) and only
  spend shares are shown. Indian city-level reporting is not used. Excluding a region is advice only:
  editing targeting resets Meta's learning phase, so it should stay a human decision.
- Encryption uses one key from `.env`. Switch to KMS envelope encryption before onboarding other agencies.
- Tested on PostgreSQL 16 in the Docker sandbox (tests, migrations, demo, dashboard). PostgreSQL row-level
  security, OAuth onboarding for outside agencies, billing: SaaS phase.

## Next steps

1. Connect your real Meta accounts (checklist above) and compare synced numbers with Ads Manager.
2. Deploy on one server with HTTPS (Meta needs a public HTTPS webhook URL).
3. Run 4–8 weeks with approvals. Track the acceptance rate before considering autonomy.
