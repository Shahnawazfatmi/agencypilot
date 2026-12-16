import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import (
    admin,
    agents,
    auth,
    clients,
    investigations,
    leads,
    meta,
    performance,
    policies,
    recommendations,
    webhooks,
)
from app.core.config import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

settings = get_settings()
if settings.app_env == "production":
    if settings.jwt_secret == "change-me-in-production" or len(settings.jwt_secret) < 32:
        raise RuntimeError("Set a strong JWT_SECRET (32+ chars) before running in production")
    if not settings.encryption_key or not settings.meta_app_secret:
        raise RuntimeError("ENCRYPTION_KEY and META_APP_SECRET are required in production")

app = FastAPI(
    title="AgencyPilot AI",
    version="0.1.0",
    description="Meta Lead Ads monitoring, lead quality and safe optimization (internal MVP).",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (auth, clients, meta, webhooks, performance, leads, policies, recommendations, agents, investigations,
          admin):
    app.include_router(r.router, prefix="/api/v1")


@app.get("/health", tags=["system"])
def health():
    return {"status": "ok", "meta_mode": settings.meta_mode}
