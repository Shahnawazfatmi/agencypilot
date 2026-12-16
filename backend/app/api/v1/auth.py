import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.db import get_db
from app.core.deps import CurrentUser, get_current_user, require_roles
from app.core.security import ADMIN_ROLES, ROLES, create_access_token, hash_password, verify_password
from app.models import Agency, AgencyMember, User

router = APIRouter(prefix="/auth", tags=["auth"])


class BootstrapIn(BaseModel):
    agency_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    password: str = Field(min_length=10)
    full_name: str | None = None


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class NewUserIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10)
    full_name: str | None = None
    role: str


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:100] or "agency"


@router.post("/bootstrap")
def bootstrap(body: BootstrapIn, db: Session = Depends(get_db)):
    """First-run setup: creates the first agency and its owner. Disabled once an agency exists."""
    if db.scalar(select(func.count(Agency.id))):
        raise HTTPException(409, "Already set up. Log in instead.")
    agency = Agency(name=body.agency_name, slug=_slug(body.agency_name))
    user = User(email=body.email.lower(), password_hash=hash_password(body.password), full_name=body.full_name)
    db.add_all([agency, user])
    db.flush()
    db.add(AgencyMember(agency_id=agency.id, user_id=user.id, role="owner"))
    audit(db, agency.id, "agency.created", actor_type="user", actor_id=str(user.id))
    db.commit()
    return {"access_token": create_access_token(str(user.id), str(agency.id)), "token_type": "bearer",
            "agency_id": agency.id, "user_id": user.id}


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password")
    member = db.scalar(select(AgencyMember).where(AgencyMember.user_id == user.id))
    if member is None:
        raise HTTPException(403, "User is not a member of any agency")
    return {"access_token": create_access_token(str(user.id), str(member.agency_id)), "token_type": "bearer",
            "role": member.role}


@router.get("/me")
def me(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    agency = db.get(Agency, user.agency_id)
    return {"user_id": user.user_id, "email": user.email, "role": user.role,
            "agency": {"id": agency.id, "name": agency.name, "kill_switch": agency.kill_switch}}


@router.post("/users")
def add_user(body: NewUserIn, user: CurrentUser = Depends(require_roles(*ADMIN_ROLES)),
             db: Session = Depends(get_db)):
    if body.role not in ROLES or body.role == "owner":
        raise HTTPException(422, f"role must be one of {', '.join(r for r in ROLES if r != 'owner')}")
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "A user with this email already exists")
    new = User(email=body.email.lower(), password_hash=hash_password(body.password), full_name=body.full_name)
    db.add(new)
    db.flush()
    db.add(AgencyMember(agency_id=user.agency_id, user_id=new.id, role=body.role))
    audit(db, user.agency_id, "user.added", actor_type="user", actor_id=str(user.user_id),
          resource_type="user", resource_id=new.id, details={"role": body.role})
    db.commit()
    return {"user_id": new.id, "email": new.email, "role": body.role}


@router.get("/users")
def list_users(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.execute(
        select(User, AgencyMember.role).join(AgencyMember, AgencyMember.user_id == User.id)
        .where(AgencyMember.agency_id == user.agency_id)
    ).all()
    return [{"user_id": u.id, "email": u.email, "full_name": u.full_name, "role": r, "is_active": u.is_active}
            for u, r in rows]
