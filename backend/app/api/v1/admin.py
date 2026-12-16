from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.db import get_db
from app.core.deps import CurrentUser, require_roles
from app.core.security import ADMIN_ROLES
from app.models import Agency

router = APIRouter(prefix="/agency", tags=["agency"])


class KillSwitchIn(BaseModel):
    enabled: bool
    reason: str | None = None


@router.post("/kill-switch")
def set_kill_switch(body: KillSwitchIn, user: CurrentUser = Depends(require_roles(*ADMIN_ROLES)),
                    db: Session = Depends(get_db)):
    """Emergency stop: while ON, the Safety Gateway blocks every change on Meta for all clients."""
    agency = db.get(Agency, user.agency_id)
    agency.kill_switch = body.enabled
    audit(db, user.agency_id, "agency.kill_switch_" + ("on" if body.enabled else "off"),
          actor_type="user", actor_id=str(user.user_id), details={"reason": body.reason})
    db.commit()
    return {"kill_switch": agency.kill_switch}
