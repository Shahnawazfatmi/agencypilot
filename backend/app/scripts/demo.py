"""End-to-end demo against the built-in Meta simulator. No Meta account or API key needed.

    python -m app.scripts.demo

Uses its own SQLite file (demo.db) and goes through the real HTTP API:
bootstrap -> clients -> Meta connection -> link accounts -> sync -> leads arrive by
signed webhook -> sales team reviews leads -> agents run -> approve via Safety Gateway.
"""
import json
import os
import pathlib
import random
import sys
from datetime import datetime, time, timedelta, timezone

os.environ.setdefault("DATABASE_URL", "sqlite:///./demo.db")
os.environ["META_MODE"] = "fake"
# The demo never spends AI credits unless you ask: python -m app.scripts.demo --ai  (3 calls, one per client)
os.environ["LLM_ENABLED"] = "true" if "--ai" in sys.argv else "false"
os.environ.setdefault("META_APP_SECRET", "demo-app-secret")
if not os.environ.get("ENCRYPTION_KEY"):
    # Prefer the key in backend/.env so the API server (and dashboard) can read the demo's leads afterwards.
    _env = pathlib.Path(__file__).resolve().parents[2] / ".env"
    _key = next((line.split("=", 1)[1].strip() for line in (_env.read_text(encoding="utf-8").splitlines() if _env.exists() else [])
                 if line.startswith("ENCRYPTION_KEY=")), "")
    if not _key:
        from cryptography.fernet import Fernet

        _key = Fernet.generate_key().decode()
    os.environ["ENCRYPTION_KEY"] = _key

from fastapi.testclient import TestClient  # noqa: E402

from app.core.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.meta.fake import REGION_CITIES, apportion, get_fake_world  # noqa: E402
from app.meta.webhooks import sign  # noqa: E402

FIRST = ["Rahul", "Priya", "Amit", "Neha", "Vikram", "Anjali", "Rohan", "Kavya", "Arjun", "Sneha", "Karan", "Pooja"]
LAST = ["Sharma", "Verma", "Gupta", "Singh", "Mehta", "Iyer", "Reddy", "Nair", "Kapoor", "Joshi"]


def hr(title: str) -> None:
    print("\n" + "=" * 78 + f"\n {title}\n" + "=" * 78)


def main() -> None:
    if os.path.exists("demo.db") and os.environ["DATABASE_URL"] == "sqlite:///./demo.db":
        engine.dispose()
        os.remove("demo.db")
    Base.metadata.create_all(engine)
    api = TestClient(app)
    world = get_fake_world()
    rng = random.Random(7)

    hr("1. First-run setup: our organisation becomes agency #1")
    r = api.post("/api/v1/auth/bootstrap", json={"agency_name": "Our Organisation", "email": "owner@example.com",
                                                   "password": "demo-password-123", "full_name": "Owner"})
    r.raise_for_status()
    H = {"Authorization": f"Bearer {r.json()['access_token']}"}
    print("Owner account created: owner@example.com / demo-password-123")

    hr("2. Create one client workspace per brand")
    clients = {}
    for name, industry, account in [("Sunrise Realty", "real_estate", "act_1001"),
                                    ("BrightPath Education", "education", "act_1002"),
                                    ("CarePlus Clinics", "healthcare", "act_1003")]:
        c = api.post("/api/v1/clients", json={"name": name, "industry": industry}, headers=H).json()
        clients[account] = c
        print(f"  + {name}")
    # BrightPath economics differ: tighter CPL target
    pol = api.get(f"/api/v1/clients/{clients['act_1002']['id']}/policy", headers=H).json()["policy"]
    pol["performance"].update({"target_cpl": 250, "max_cpl": 450})
    pol["daily_spend_limit"] = 8000
    api.put(f"/api/v1/clients/{clients['act_1002']['id']}/policy", json=pol, headers=H).raise_for_status()
    print("  BrightPath policy: target CPL Rs 250, max Rs 450, daily spend limit Rs 8,000")

    hr("3. Connect Meta (system-user token) and map ad accounts to clients")
    conn = api.post("/api/v1/meta/connections", json={"label": "Business Manager system user",
                                                      "access_token": "fake-system-user-token"}, headers=H).json()
    print(f"  Connected as: {conn['meta_user_name']}  | permissions: {', '.join(conn['scopes'])}")
    assert "access_token" not in json.dumps(conn), "token must never be returned"
    for acct in conn["ad_accounts"]:
        api.post(f"/api/v1/meta/ad-accounts/{acct['id']}/link",
                 json={"client_id": clients[acct["meta_account_id"]]["id"]}, headers=H).raise_for_status()
        print(f"  {acct['meta_account_id']} {acct['name']:<22} -> {clients[acct['meta_account_id']]['name']}")

    hr("4. Data Sync Agent: pull campaigns, ad sets, ads and 30 days of insights")
    res = api.post("/api/v1/meta/sync", json={"wait": True}, headers=H).json()["results"]
    for s in res:
        print(f"  {s['account']}: {s['campaigns']} campaigns, {s['adsets']} ad sets, {s['ads']} ads, "
              f"{s['insight_rows']} daily rows")

    hr("5. Lead Capture Agent: leads arrive through signed Meta webhooks")
    secret = os.environ["META_APP_SECRET"]
    today = world.today
    dup_pool = ["+91 98111 22334", "+91 98111 22334", "9811122334"]
    sent = 0
    for adset_id, adset in world.adsets.items():
        if adset["status"] != "ACTIVE":
            continue
        prof = world.profile(adset_id)
        recent = sum(world.daily.get((adset_id, today - timedelta(days=d)), {}).get("leads", 0) for d in range(1, 8))
        # Leads come from each region in proportion to Meta's numbers; weak regions send more junk.
        counts = apportion(min(recent, 25), [r[2] for r in prof.regions])
        regions = [r for r, n in zip(prof.regions, counts) for _ in range(n)]
        rng.shuffle(regions)
        for region, _, _, junk_factor in regions:
            junk = rng.random() < min(prof.junk_rate * junk_factor, 0.95)
            name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            phone = f"+91 9{rng.randint(100000000, 999999999)}"
            if junk:
                kind = rng.choice(["bad_phone", "dup", "test"])
                phone = {"bad_phone": "12345", "dup": rng.choice(dup_pool), "test": phone}[kind]
                if kind == "test":
                    name = "test lead"
            fields = [{"name": "full_name", "values": [name]}, {"name": "phone_number", "values": [phone]},
                      {"name": "city", "values": [rng.choice(REGION_CITIES[region])]}]
            created = datetime.combine(today - timedelta(days=rng.randint(1, 7)), time(rng.randint(8, 21)),
                                       tzinfo=timezone.utc)
            ad_id = f"{adset_id}{rng.choice([1, 2])}"
            lead_id = world.new_lead(ad_id, fields, created)
            body = json.dumps({"object": "page", "entry": [{"id": "page1", "time": 0, "changes": [
                {"field": "leadgen", "value": {"leadgen_id": lead_id, "page_id": "page1", "form_id": "f1",
                                               "ad_id": ad_id, "adgroup_id": adset_id}}]}]}).encode()
            api.post("/api/v1/webhooks/meta", content=body,
                     headers={"X-Hub-Signature-256": sign(secret, body), "Content-Type": "application/json"})
            sent += 1
    bad = api.post("/api/v1/webhooks/meta", content=b'{"object":"page"}', headers={"X-Hub-Signature-256": "sha256=bad"})
    print(f"  {sent} leads received, encrypted and linked to their ad set")
    print(f"  Forged webhook (bad signature) rejected with HTTP {bad.status_code}")

    hr("6. Sales team reviews leads (this is what powers cost per QUALIFIED lead)")
    reviewed = 0
    for account, c in clients.items():
        for lead in api.get(f"/api/v1/clients/{c['id']}/leads?limit=500", headers=H).json():
            prof = next(p for p in world.adsets.values() if p["name"] == lead["adset"])
            p = world.profile(prof["id"])
            if rng.random() > 0.8:
                continue  # 20% not reviewed yet
            factor = next((r[3] for r in p.regions if lead["city"] in REGION_CITIES[r[0]]), 1.0)
            if lead["is_junk_suspected"] or rng.random() < p.junk_rate * 0.5 * factor:
                status = "junk"
            else:
                status = "qualified" if rng.random() < p.qualify_rate / max(1 - p.junk_rate, 0.1) else "contacted"
            api.patch(f"/api/v1/leads/{lead['id']}", json={"status": status}, headers=H).raise_for_status()
            reviewed += 1
    print(f"  {reviewed} leads marked qualified / junk / contacted")

    hr("7. Monitor + Optimization + Reporting agents")
    for account, c in clients.items():
        out = api.post(f"/api/v1/agents/run/{c['id']}", json={"sync": False, "report": True}, headers=H).json()
        print(f"\n--- {c['name']} ---")
        for f in out["optimize"]["findings"]:
            for x in f["findings"]:
                print(f"  [{x['severity']:<8}] {x['title']}")
        print(f"\n  Daily report ({out['report']['generated_by']}):")
        print("  " + out["report"]["text"].replace("\n", "\n  "))

    hr("7b. Location check: where the money goes (Meta regions) vs where leads say they are")
    bp = clients["act_1002"]["id"]
    perf = api.get(f"/api/v1/clients/{bp}/performance", headers=H).json()
    print(f"  BrightPath, {'region':<16}{'spend':>10}{'leads':>7}{'CPL':>8}  flagged in")
    for loc in perf["locations"]:
        cpl = f"{loc['cpl']:,.0f}" if loc["cpl"] else "-"
        print(f"  {'':<11}{loc['location']:<16}{loc['spend']:>10,.0f}{loc['leads']:>7}{cpl:>8}  "
              f"{', '.join(loc['flagged_in']) or '-'}")
    print("  Lead-form cities:", ", ".join(f"{c['city']} {c['leads']} ({c['junk']} junk)" for c in perf["lead_cities"]))

    hr("8. Dashboard (last 7 days)")
    d = api.get("/api/v1/dashboard", headers=H).json()
    print(f"  {'Client':<22}{'Spend':>12}{'Leads':>8}{'CPL':>10}{'Qual. CPL':>12}{'Approvals':>11}")
    for row in d["clients"]:
        t = row["last_7_days"]
        qcpl = f"{t['qualified_cpl']:,.0f}" if t["qualified_cpl"] else "-"
        print(f"  {row['name']:<22}{t['spend']:>12,.0f}{t['leads']:>8}{t['cpl'] or 0:>10,.0f}{qcpl:>12}"
              f"{row['pending_approvals']:>11}")

    hr("9. Approve recommendations through the Safety Gateway")
    recs = api.get("/api/v1/recommendations?status=pending", headers=H).json()
    for rec in recs:
        print(f"  - {rec['client']}: {rec['title']}")
    if recs:
        top = recs[0]
        out = api.post(f"/api/v1/recommendations/{top['id']}/approve", headers=H).json()
        print(f"\n  Approved: {top['title']}")
        print(f"  Gateway result: {out['status']}  before={out.get('before')}  after={out.get('after')}")
        api.post("/api/v1/agency/kill-switch", json={"enabled": True, "reason": "demo"}, headers=H)
        if len(recs) > 1:
            out2 = api.post(f"/api/v1/recommendations/{recs[1]['id']}/approve", headers=H).json()
            print(f"\n  Kill switch ON, approving '{recs[1]['title']}' -> {out2['status']} "
                  f"({', '.join(out2.get('failed_checks', []))})")
        api.post("/api/v1/agency/kill-switch", json={"enabled": False}, headers=H)

    hr("Done")
    print("  Audit events recorded:", len(api.get("/api/v1/audit?limit=1000", headers=H).json()))
    print("  Explore the API: uvicorn app.main:app --reload  then open http://localhost:8000/docs")
    print("  (set DATABASE_URL=sqlite:///./demo.db to browse this demo's data)")


if __name__ == "__main__":
    sys.exit(main())
