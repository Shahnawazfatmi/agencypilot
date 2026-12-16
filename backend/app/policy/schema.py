"""Client policy: the rulebook the agents and the Safety Gateway must follow.

Amounts are in major currency units (rupees) for readability; code converts budgets to
Meta minor units (x100) where needed. These are starting defaults: set them per client
from the advertiser's real economics.
"""
from pydantic import BaseModel, Field, model_validator


class PerformanceRules(BaseModel):
    target_cpl: float = Field(300, gt=0, description="Cost per lead you are happy with")
    max_cpl: float = Field(500, gt=0, description="Above this (with enough data) the ad set is a problem")
    target_qualified_cpl: float | None = Field(None, gt=0, description="Target cost per QUALIFIED lead")
    min_spend_before_action: float = Field(1000, ge=0)
    min_leads_for_cpl_decision: int = Field(5, ge=1)
    evaluation_window_days: int = Field(7, ge=3, le=30)
    min_reviewed_leads_for_quality: int = Field(5, ge=1)
    cpl_spike_percent: float = Field(40, gt=0, description="CPL rise vs previous period that counts as a spike")
    scale_when_cpl_below_target_percent: float = Field(
        80, gt=0, le=100, description="Scale up only when CPL <= this % of target"
    )
    pause_when_cpl_above_max_percent: float = Field(
        130, ge=100, description="Pause (instead of cutting budget) when CPL >= this % of max"
    )
    fatigue_frequency: float = Field(3.5, gt=1)
    fatigue_ctr_drop_percent: float = Field(25, gt=0, lt=100)
    max_junk_rate_percent: float = Field(50, gt=0, le=100)

    @model_validator(mode="after")
    def _check(self):
        if self.max_cpl < self.target_cpl:
            raise ValueError("max_cpl must be >= target_cpl")
        return self


class BudgetRules(BaseModel):
    max_increase_percent: float = Field(10, gt=0, le=50)
    max_decrease_percent: float = Field(20, gt=0, le=90)
    max_actions_per_day: int = Field(5, ge=0, le=50)
    cooldown_hours: int = Field(24, ge=0, le=168)
    min_daily_budget: float = Field(200, ge=0)


class LeadRules(BaseModel):
    phone_country: str = "IN"
    duplicate_window_days: int = Field(30, ge=1, le=365)
    allowed_cities: list[str] = Field(default_factory=list, description="Empty = any city")


class LocationRules(BaseModel):
    """When a location inside an ad set is flagged as much more expensive than the rest of it."""

    enabled: bool = True
    min_spend_per_location: float = Field(
        1000, ge=0, description="Judge a location only after this much spend on it in the window"
    )
    cpl_ratio_to_flag: float = Field(
        1.8, ge=1.2, le=10, description="Flag when its CPL is at least this many times the rest of the ad set"
    )
    protected_locations: list[str] = Field(
        default_factory=list, description="Never suggest excluding these (for example where the project is)"
    )


class SafetyRules(BaseModel):
    automation_enabled: bool = True  # agents may analyse and recommend
    kill_switch: bool = False  # blocks every execution for this client
    allow_adset_pause: bool = True
    allow_adset_resume: bool = False
    allow_budget_changes: bool = True
    require_approval: bool = True  # MVP: always true (human clicks Approve)


class ClientPolicyModel(BaseModel):
    currency: str = "INR"
    daily_spend_limit: float | None = Field(
        None, gt=0, description="Cap on the SUM of active ad set daily budgets in the account(s)"
    )
    performance: PerformanceRules = Field(default_factory=PerformanceRules)
    budget: BudgetRules = Field(default_factory=BudgetRules)
    leads: LeadRules = Field(default_factory=LeadRules)
    locations: LocationRules = Field(default_factory=LocationRules)
    safety: SafetyRules = Field(default_factory=SafetyRules)

    @model_validator(mode="after")
    def _approval_required_in_mvp(self):
        if not self.safety.require_approval:
            raise ValueError("Autonomous execution is not enabled in the MVP: require_approval must be true")
        return self


def to_minor(amount_major: float) -> int:
    return int(round(amount_major * 100))


def to_major(amount_minor: int | None) -> float | None:
    return None if amount_minor is None else amount_minor / 100.0
