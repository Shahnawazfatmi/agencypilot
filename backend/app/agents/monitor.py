"""Agent 3 - Performance Monitor Agent (code and rules, no AI).

Compares each ad set with the client's targets AND with its own previous period, and
raises findings only when there is enough data to judge. This is what makes it smarter
than a fixed "pause if CPL > X" rule:
  * no judgement on too little data
  * hands off ad sets in Meta's learning phase
  * compares against history, not only a fixed number
  * uses qualified leads (sales team feedback) when available
  * suggests a likely cause (fatigue, form/offer problem, junk traffic)
  * finds a location that wastes money inside an otherwise healthy ad set
"""
from dataclasses import dataclass, field

from app.agents.locations import LocationAssessment, LocationStats, assess_locations
from app.agents.metrics import AdSetMetrics
from app.policy.schema import ClientPolicyModel


@dataclass
class Finding:
    code: str
    severity: str  # critical | warning | info | positive
    title: str
    detail: str
    evidence: dict = field(default_factory=dict)


def wilson_lower(k: int, n: int, z: float = 1.96) -> float:
    """95% lower confidence bound of a rate. 5 junk of 10 -> 0.24, 8 of 9 -> 0.57.

    Used so a handful of bad leads in a small sample never pauses a good ad set.
    """
    if n <= 0:
        return 0.0
    p = k / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * ((p * (1 - p) + z * z / (4 * n)) / n) ** 0.5
    return max(0.0, (centre - margin) / denom)


def _pct(a: float, b: float) -> float:
    return (a - b) / b * 100 if b else 0.0


def _rs(x: float | None) -> str:
    return "n/a" if x is None else f"Rs {x:,.0f}"


def location_findings(cur: AdSetMetrics, assessment: LocationAssessment, ev: dict) -> list[Finding]:
    out = []
    for x in assessment.flagged:
        share = (x.share_of_spend or 0) * 100
        if x.leads:
            title = f"{cur.name}: {x.location} costs {_rs(x.cpl)} per lead vs {_rs(x.rest_cpl)} elsewhere"
        else:
            title = f"{cur.name}: {_rs(x.spend)} spent in {x.location}, 0 leads"
        detail = (f"{x.location} took {share:.0f}% of the spend ({_rs(x.spend)}) but brought {x.leads} lead(s); "
                  f"at the cost of the rest of this ad set it should have brought about {x.expected_leads:.0f}. "
                  "Meta estimates location from where people were, so check the lead-form cities too.")
        out.append(Finding("location_underperforming", "warning", title, detail, {
            **ev, "location": x.location, "location_spend": round(x.spend, 2), "location_leads": x.leads,
            "location_cpl": round(x.cpl, 2) if x.cpl else None, "rest_cpl": round(x.rest_cpl, 2),
            "expected_leads": round(x.expected_leads, 1), "share_of_spend_pct": round(share, 1),
            "wasted_spend": round(x.wasted_spend or 0, 2), "p_value": round(x.p_value, 4)}))
    return out


def evaluate_adset(cur: AdSetMetrics, base: AdSetMetrics | None, policy: ClientPolicyModel,
                   locations: list[LocationStats] | None = None) -> list[Finding]:
    p = policy.performance
    ev = {
        "spend": round(cur.spend, 2), "leads": cur.leads, "cpl": round(cur.cpl, 2) if cur.cpl else None,
        "ctr": round(cur.ctr, 4) if cur.ctr else None, "frequency": round(cur.frequency, 2) if cur.frequency else None,
        "clicks": cur.clicks, "days": cur.days_with_data, "target_cpl": p.target_cpl, "max_cpl": p.max_cpl,
        "reviewed_leads": cur.reviewed, "qualified": cur.qualified, "junk": cur.junk,
        "suspected_junk": cur.suspected_junk, "leads_captured": cur.leads_captured,
    }
    if base is not None:
        ev.update({
            "baseline_spend": round(base.spend, 2), "baseline_leads": base.leads,
            "baseline_cpl": round(base.cpl, 2) if base.cpl else None,
            "baseline_ctr": round(base.ctr, 4) if base.ctr else None,
        })

    if not cur.is_active:
        return []
    if cur.is_learning:
        return [Finding("learning", "info", f"{cur.name} is still in Meta's learning phase",
                        "No changes while Meta is learning - edits now usually raise costs.", ev)]

    enough_spend = cur.spend >= p.min_spend_before_action
    enough_leads = cur.leads >= p.min_leads_for_cpl_decision
    if not enough_spend and not enough_leads:
        return [Finding("insufficient_data", "info", f"{cur.name}: too early to judge",
                        f"Only {_rs(cur.spend)} spent and {cur.leads} lead(s) in {cur.days_with_data} day(s).", ev)]

    findings: list[Finding] = []

    # 1. Spending without leads
    if cur.leads == 0 and cur.spend >= max(p.min_spend_before_action, 2 * p.target_cpl):
        cause = ("People click but don't submit: check the lead form, offer or landing step."
                 if cur.clicks >= 50 else "Few clicks too: the audience or creative is not working.")
        findings.append(Finding("spend_no_leads", "critical", f"{cur.name}: {_rs(cur.spend)} spent, 0 leads",
                                cause, ev))

    # 2. CPL far above the maximum
    if enough_leads and cur.cpl and cur.cpl > p.max_cpl:
        findings.append(Finding("cpl_above_max", "critical",
                                f"{cur.name}: CPL {_rs(cur.cpl)} is above the max {_rs(p.max_cpl)}",
                                f"{cur.leads} leads for {_rs(cur.spend)} in {cur.days_with_data} days.", ev))

    # 3. Lead quality (sales team feedback)
    if cur.reviewed >= p.min_reviewed_leads_for_quality:
        jr = (cur.junk_rate or 0) * 100
        confident_jr = wilson_lower(cur.junk, cur.reviewed) * 100
        if confident_jr >= p.max_junk_rate_percent:
            findings.append(Finding("high_junk_rate", "critical",
                                    f"{cur.name}: {jr:.0f}% of reviewed leads are junk",
                                    f"{cur.junk} of {cur.reviewed} reviewed leads marked junk by sales.",
                                    {**ev, "junk_rate_lower_bound": round(confident_jr, 1)}))
        elif jr >= p.max_junk_rate_percent:
            findings.append(Finding("junk_watch", "info",
                                    f"{cur.name}: {jr:.0f}% junk, but only {cur.reviewed} leads reviewed",
                                    "Not enough reviewed leads to be sure - review more before acting.", ev))
        qcpl = cur.qualified_cpl
        if p.target_qualified_cpl and qcpl and qcpl > 1.5 * p.target_qualified_cpl:
            findings.append(Finding("poor_lead_quality", "warning",
                                    f"{cur.name}: cost per qualified lead {_rs(qcpl)}",
                                    f"Target is {_rs(p.target_qualified_cpl)}; cheap leads that don't qualify.", ev))
    elif cur.leads_captured >= 10 and cur.suspected_junk / cur.leads_captured >= 0.5:
        findings.append(Finding("suspected_junk", "warning",
                                f"{cur.name}: {cur.suspected_junk} of {cur.leads_captured} leads look like junk",
                                "Fake/duplicate numbers detected. Ask sales to review these leads to confirm.", ev))

    # 4. Sudden CPL rise compared with the previous period
    if (base is not None and enough_leads and base.leads >= p.min_leads_for_cpl_decision
            and cur.cpl and base.cpl and cur.cpl > p.target_cpl):
        rise = _pct(cur.cpl, base.cpl)
        if rise >= p.cpl_spike_percent:
            findings.append(Finding("cpl_spike", "warning",
                                    f"{cur.name}: CPL up {rise:.0f}% vs previous {p.evaluation_window_days} days",
                                    f"{_rs(base.cpl)} -> {_rs(cur.cpl)}.", {**ev, "cpl_change_percent": round(rise, 1)}))

    # 5. Creative fatigue: people have seen it too often and stopped clicking
    if (base is not None and cur.frequency and cur.frequency >= p.fatigue_frequency
            and cur.ctr and base.ctr):
        drop = -_pct(cur.ctr, base.ctr)
        if drop >= p.fatigue_ctr_drop_percent:
            findings.append(Finding("creative_fatigue", "warning",
                                    f"{cur.name} looks fatigued",
                                    f"Frequency {cur.frequency:.1f} and click rate down {drop:.0f}%. "
                                    "Replace the creative rather than cutting budget.",
                                    {**ev, "ctr_drop_percent": round(drop, 1)}))

    # 6. One location much worse than the rest of the ad set (Meta's region numbers)
    if locations:
        findings.extend(location_findings(cur, assess_locations(locations, cur.leads, policy), ev))

    # 7. Efficient and stable -> candidate to scale
    bad = {"spend_no_leads", "cpl_above_max", "high_junk_rate", "poor_lead_quality", "cpl_spike", "suspected_junk"}
    if not bad.intersection(f.code for f in findings) and enough_leads and cur.cpl:
        good_cpl = cur.cpl <= p.target_cpl * p.scale_when_cpl_below_target_percent / 100
        stable = base is None or base.leads < p.min_leads_for_cpl_decision or (
            base.cpl is not None and base.cpl <= p.target_cpl * 1.1)
        quality_ok = cur.reviewed < p.min_reviewed_leads_for_quality or (
            (cur.junk_rate or 0) * 100 < p.max_junk_rate_percent / 2)
        if good_cpl and stable and quality_ok:
            findings.append(Finding("efficient", "positive",
                                    f"{cur.name}: CPL {_rs(cur.cpl)} vs target {_rs(p.target_cpl)}",
                                    "Consistently efficient - candidate for more budget.", ev))
    return findings
