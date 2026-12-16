"""Run the Investigator agent on one ad set from the command line.

    python -m app.scripts.investigate "Gurgaon - Video 1" --dry-run   # no AI call: shows what the AI would get
    python -m app.scripts.investigate "Gurgaon - Video 1"             # one real investigation (counts to the cap)

Uses DATABASE_URL (for the demo data: set DATABASE_URL=sqlite:///./demo.db).
"""
import argparse
import json
import sys
from types import SimpleNamespace

from sqlalchemy import delete, select

from app.agents.investigator import TOOLS, InvestigatorUnavailable, investigate_adset
from app.core.db import SessionLocal
from app.models import AdAccount, AdSet, AgentRun, AuditLog


class _DryRun:
    """Stand-in for the AI: calls every read-only tool once, then gives a placeholder answer."""

    def __init__(self, adset_code_hint: str):
        self.responses, self.round, self.hint = self, 0, adset_code_hint
        self.sizes: list[tuple[str, int]] = []

    def create(self, **kw):
        self.round += 1
        if self.round == 1:
            brief = kw["input"][0]["content"]
            tools = json.dumps(kw["tools"])
            self.sizes += [("instructions", len(kw["instructions"])), ("tool definitions", len(tools)),
                           ("brief", len(brief))]
            print("\nBrief sent to the AI:\n" + brief)
            code = json.loads(brief.split("\n", 1)[1])["adset"]["code"]
            names = [t["name"] for t in TOOLS if t["name"] != "submit_diagnosis"]
            calls = [(n, {} if n == "compare_adsets" else
                      {"adset": code, **({"days": 14} if n in ("get_daily_trend", "get_lead_quality") else {})})
                     for n in names]
        else:
            for item in kw["input"]:
                if isinstance(item, dict) and item.get("type") == "function_call_output":
                    self.sizes.append((f"result {item['call_id']}", len(item["output"])))
            calls = [("submit_diagnosis", {"root_cause": "other", "confidence": "low", "summary": "dry run",
                                           "evidence": [], "recommended_action": "no_action", "target": None,
                                           "budget_change_percent": None, "expected_impact": "",
                                           "watch_next": ""})]
        output = [SimpleNamespace(type="function_call", name=n, arguments=json.dumps(a), call_id=f"{n}",
                                  model_dump=lambda n=n, a=a, **_: {"type": "function_call", "name": n,
                                                                     "arguments": json.dumps(a), "call_id": n})
                  for n, a in calls]
        return SimpleNamespace(status="completed", incomplete_details=None, output=output,
                               usage=SimpleNamespace(input_tokens=0, output_tokens=0,
                                                     input_tokens_details=SimpleNamespace(cached_tokens=0)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("adset_name")
    ap.add_argument("--dry-run", action="store_true", help="no AI call; show the data the AI would receive")
    args = ap.parse_args()
    with SessionLocal() as db:
        row = db.execute(select(AdSet, AdAccount).join(AdAccount, AdAccount.id == AdSet.ad_account_id)
                         .where(AdSet.name == args.adset_name, AdAccount.client_id.is_not(None))).first()
        if row is None:
            print(f"No ad set named '{args.adset_name}'")
            return 1
        adset, acct = row
        fake = _DryRun("") if args.dry_run else None
        try:
            inv = investigate_adset(db, acct.agency_id, acct.client_id, adset.id, trigger="manual", client=fake)
        except InvestigatorUnavailable as exc:
            print(f"Not run: {exc}")
            return 1
        if fake:
            print("\nWhat the AI would read (characters; roughly 4 characters per token):")
            for name, n in fake.sizes:
                print(f"  {name:<34}{n:>7,}")
            for step in inv.steps:
                if step.get("result"):
                    print(f"\n{step['tool']}:\n  {step['result'][:600]}")
            # A dry run leaves nothing behind and doesn't count to the daily cap.
            db.execute(delete(AuditLog).where(AuditLog.resource_id == str(inv.id)))
            run = db.get(AgentRun, inv.agent_run_id)
            db.delete(inv)
            db.flush()
            db.delete(run)
            db.commit()
            return 0
        print(f"\nStatus: {inv.status}  {inv.error or ''}")
        print("Steps:")
        for s in inv.steps:
            print(f"  {s['step']}. {s['tool']} {json.dumps(s['args'])}")
        print(f"\nRoot cause: {inv.root_cause} (confidence {inv.confidence})")
        print(f"Summary: {inv.summary}")
        for e in inv.evidence or []:
            print(f"  - {e}")
        print(f"Recommended: {inv.recommended_action} {inv.action_params}")
        print(f"Expected impact: {inv.expected_impact}\nWatch next: {inv.watch_next}\nOutcome: {inv.outcome}")
        print(f"\nAI calls {inv.llm_calls}, tool calls {inv.tool_calls}, tokens in {inv.input_tokens:,} "
              f"(cached {inv.cached_input_tokens:,}) / out {inv.output_tokens:,}, model {inv.model}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
