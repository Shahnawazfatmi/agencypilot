import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.db import get_db
from app.core.deps import CurrentUser, get_client_for_user, get_current_user, require_roles
from app.core.security import ADMIN_ROLES
from app.policy.schema import ClientPolicyModel
from app.policy.service import get_active_policy, get_active_policy_row, save_policy

router = APIRouter(prefix="/clients/{client_id}/policy", tags=["policy"])


@router.get("")
def get_policy(client_id: uuid.UUID, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    get_client_for_user(db, user, client_id)
    row = get_active_policy_row(db, user.agency_id, client_id)
    return {"version": row.version if row else 0,
            "policy": get_active_policy(db, user.agency_id, client_id).model_dump()}


@router.put("")
def put_policy(client_id: uuid.UUID, body: ClientPolicyModel,
               user: CurrentUser = Depends(require_roles(*ADMIN_ROLES)), db: Session = Depends(get_db)):
    """Validated by the schema (e.g. max_cpl >= target_cpl, change limits). Saved as a new version."""
    get_client_for_user(db, user, client_id)
    row = save_policy(db, user.agency_id, client_id, body, user.user_id)
    audit(db, user.agency_id, "policy.updated", actor_type="user", actor_id=str(user.user_id),
          resource_type="client", resource_id=client_id, details={"version": row.version})
    db.commit()
    return {"version": row.version, "policy": body.model_dump()}
