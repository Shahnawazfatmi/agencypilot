"""Runs the agents for one client in order: sync -> monitor/optimize -> (investigate) -> (report)."""
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.investigator import auto_investigate
from app.agents.optimizer import run_monitor_and_optimize
from app.agents.reporting import generate_daily_report
from app.agents.sync import sync_client
from app.models import AdAccount, Client

log = logging.getLogger(__name__)


def run_client_cycle(db: Session, agency_id: uuid.UUID, client_id: uuid.UUID, *, sync: bool = True,
                     report: bool = False, notify: bool = False, investigate: bool = False,
                     trigger: str = "schedule") -> dict:
    out: dict = {"client_id": str(client_id)}
    if sync:
        out["sync"] = sync_client(db, agency_id, client_id, trigger=trigger)
    out["optimize"] = run_monitor_and_optimize(db, agency_id, client_id, trigger=trigger)
    if investigate:  # AI calls: only the scheduled cycle does this, within the daily cap
        try:
            out["investigate"] = auto_investigate(db, agency_id, client_id, out["optimize"])
        except Exception:
            log.exception("Automatic investigation failed for client %s", client_id)
            db.rollback()
    if report:
        r = generate_daily_report(db, agency_id, client_id, notify=notify, trigger=trigger)
        out["report"] = {"id": str(r.id), "generated_by": r.generated_by, "text": r.text}
    return out


def clients_with_accounts(db: Session) -> list[tuple[uuid.UUID, uuid.UUID]]:
    rows = db.execute(
        select(Client.agency_id, Client.id).where(
            Client.status == "active",
            Client.id.in_(select(AdAccount.client_id).where(AdAccount.is_active.is_(True))),
        )
    ).all()
    return [(a, c) for a, c in rows]


def run_all_clients(db: Session, **kwargs) -> int:
    """One failing client must not stop the others."""
    n = 0
    for agency_id, client_id in clients_with_accounts(db):
        try:
            run_client_cycle(db, agency_id, client_id, **kwargs)
            n += 1
        except Exception:
            log.exception("Agent cycle failed for client %s", client_id)
            db.rollback()
    return n
