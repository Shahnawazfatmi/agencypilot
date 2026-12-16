"""Background scheduler. Run as a separate process:  python -m app.worker

Schedule (starting values - tune to account volume and Meta rate limits):
  * every 60 min   : sync all mapped ad accounts
  * every 3 hours  : monitor + optimize every client, then the Investigator agent looks into
                     new problems (AI; capped by INVESTIGATOR_MAX_PER_DAY, 24h cooldown per ad set)
  * daily at 08:00 : daily summary per client (Slack/email)
  * every 30 min   : retry unmapped/failed lead webhooks, expire stale recommendations
"""
import logging

from apscheduler.schedulers.blocking import BlockingScheduler

from app.agents.lead_capture import backfill_lead_cities, retry_unmapped
from app.agents.optimizer import expire_stale_recommendations
from app.agents.pipeline import clients_with_accounts, run_all_clients
from app.agents.reporting import generate_daily_report
from app.agents.sync import sync_all
from app.core.config import get_settings
from app.core.db import SessionLocal

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("agencypilot.worker")


def job_sync() -> None:
    with SessionLocal() as db:
        results = sync_all(db)
        log.info("Sync done: %d accounts", len(results))


def job_optimize() -> None:
    with SessionLocal() as db:
        n = run_all_clients(db, sync=False, investigate=True)
        log.info("Monitor/optimize/investigate done for %d clients", n)


def job_daily_reports() -> None:
    with SessionLocal() as db:
        for agency_id, client_id in clients_with_accounts(db):
            try:
                generate_daily_report(db, agency_id, client_id, notify=True)
            except Exception:
                log.exception("Daily report failed for client %s", client_id)
                db.rollback()


def job_housekeeping() -> None:
    with SessionLocal() as db:
        retried = retry_unmapped(db)
        expired = expire_stale_recommendations(db)
        cities = backfill_lead_cities(db)
        if retried or expired or cities:
            log.info("Housekeeping: %d leads recovered, %d recommendations expired, %d lead cities filled",
                     retried, expired, cities)


def main() -> None:
    s = get_settings()
    sched = BlockingScheduler(timezone=s.scheduler_timezone)
    # max_instances=1 + coalesce: never run two overlapping cycles of the same job
    common = {"max_instances": 1, "coalesce": True}
    sched.add_job(job_sync, "interval", minutes=60, id="sync", **common)
    sched.add_job(job_optimize, "cron", hour="*/3", minute=15, id="optimize", **common)
    sched.add_job(job_daily_reports, "cron", hour=s.report_hour_local, minute=0, id="daily_reports", **common)
    sched.add_job(job_housekeeping, "interval", minutes=30, id="housekeeping", **common)
    log.info("Worker started (timezone %s)", s.scheduler_timezone)
    job_sync()
    sched.start()


if __name__ == "__main__":
    main()
