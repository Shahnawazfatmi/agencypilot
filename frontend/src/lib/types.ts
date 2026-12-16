// Shapes returned by the FastAPI backend (backend/app/api/v1). Keep in sync when the API changes.

export type Role = "owner" | "admin" | "media_buyer" | "analyst" | "sales";

export type Me = {
  user_id: string;
  email: string;
  role: Role;
  agency: { id: string; name: string; kill_switch: boolean };
};

export type Totals = {
  spend: number;
  leads: number;
  cpl: number | null;
  clicks: number;
  impressions: number;
  ctr: number | null;
  leads_captured: number;
  reviewed: number;
  qualified: number;
  junk: number;
  converted: number;
  qualified_cpl: number | null;
};

export type CplStatus = "good" | "warning" | "bad" | null;

export type DashboardRow = {
  client_id: string;
  name: string;
  last_7_days: Totals;
  target_cpl: number;
  cpl_status: CplStatus;
  pending_approvals: number;
  leads_to_review: number;
};

export type Dashboard = { window: { start: string; end: string }; clients: DashboardRow[] };

export type AdAccountBrief = { id: string; meta_account_id: string; name: string | null; last_synced_at: string | null };

export type Client = {
  id: string;
  name: string;
  industry: string | null;
  timezone: string;
  currency: string;
  status: "active" | "archived";
  created_at: string;
  ad_accounts?: AdAccountBrief[];
  policy_version?: number | null;
};

export type Finding = { code: string; severity: "critical" | "warning" | "info" | "positive"; title: string; detail: string };

export type AdSetPerf = {
  adset_id: string;
  name: string;
  campaign_name: string | null;
  status: string | null;
  effective_status: string | null;
  learning_status: string | null;
  daily_budget: number | null;
  spend: number;
  impressions: number;
  clicks: number;
  leads: number;
  cpl: number | null;
  ctr: number | null;
  frequency: number | null;
  reviewed: number;
  qualified: number;
  junk: number;
  junk_rate: number | null;
  qualified_cpl: number | null;
  baseline: { spend: number; leads: number; cpl: number | null; ctr: number | null } | null;
  findings: Finding[];
  locations: LocationPerf[];
  location_note: string | null;
};

/** One region inside an ad set (Meta's estimate of where people were), compared with the rest of that ad set. */
export type LocationPerf = {
  location: string;
  spend: number;
  impressions: number;
  clicks: number;
  leads: number;
  cpl: number | null;
  ctr: number | null;
  share_of_spend: number | null;
  rest_cpl: number | null;
  expected_leads: number | null;
  p_value: number | null;
  significantly_worse: boolean;
  protected: boolean;
  flagged: boolean;
  wasted_spend: number | null;
};

/** A region across all ad sets of a client; `flagged_in` lists the ad sets where it is clearly worse. */
export type ClientLocation = LocationPerf & { flagged_in: string[] };

/** What leads typed as their city, with the sales team's verdicts. Counts only. */
export type LeadCity = {
  city: string;
  leads: number;
  reviewed: number;
  qualified: number;
  junk: number;
  suspected_junk: number;
  junk_rate: number | null;
  qualify_rate: number | null;
};

export type Performance = {
  client: { id: string; name: string; currency: string };
  window: { start: string; end: string };
  baseline_window: { start: string; end: string };
  targets: { target_cpl: number; max_cpl: number; target_qualified_cpl: number | null };
  totals: Totals;
  baseline_totals: Totals;
  adsets: AdSetPerf[];
  locations: ClientLocation[];
  lead_cities: LeadCity[];
  protected_locations: string[];
};

export type RecStatus = "pending" | "executed" | "rejected" | "blocked" | "failed" | "expired" | "info";

export type GatewayCheck = { name: string; passed: boolean; detail: string };

export type Recommendation = {
  id: string;
  client_id: string;
  client: string | null;
  adset_id: string | null;
  adset: string | null;
  action_type: "pause_adset" | "resume_adset" | "update_budget" | "advice";
  title: string;
  reason: string;
  params: Record<string, unknown>;
  evidence: { findings?: { code: string; title: string; detail: string }[]; metrics?: Record<string, unknown> };
  finding_codes: string[];
  expected_daily_impact: number | null;
  priority: number;
  status: RecStatus;
  policy_result: { allowed?: boolean; checks?: GatewayCheck[] } | null;
  created_at: string;
  expires_at: string | null;
  decided_at: string | null;
  investigation_id: string | null;
  ai_diagnosis: AiDiagnosisBrief | null;
};

export type Confidence = "low" | "medium" | "high";

/** The Investigator agent's diagnosis shown next to a suggestion (linked, or the latest for that ad set). */
export type AiDiagnosisBrief = {
  id: string;
  root_cause: string | null;
  root_cause_label: string | null;
  confidence: Confidence | null;
  summary: string | null;
  recommended_action: string | null;
  action_label: string | null;
  agrees: boolean;
  proposed_by_ai: boolean;
};

export type InvestigationStep = {
  step: number;
  tool: string;
  args: Record<string, unknown>;
  result?: string;
  truncated?: boolean;
};

export type Investigation = {
  id: string;
  client_id: string;
  client: string | null;
  adset_id: string;
  adset: string | null;
  trigger: "auto" | "manual";
  trigger_codes: string[];
  status: "running" | "completed" | "failed";
  root_cause: string | null;
  root_cause_label: string | null;
  confidence: Confidence | null;
  summary: string | null;
  evidence: string[];
  recommended_action: string | null;
  action_label: string | null;
  action_params: { target?: string | null; budget_change_percent?: number | null; location?: string | null } | null;
  expected_impact: string | null;
  watch_next: string | null;
  outcome: string | null;
  recommendation_id: string | null;
  model: string | null;
  llm_calls: number;
  tool_calls: number;
  input_tokens: number;
  cached_input_tokens: number;
  output_tokens: number;
  error: string | null;
  started_at: string;
  completed_at: string | null;
  steps?: InvestigationStep[];
  codes?: Record<string, string>;
};

export type InvestigatorStatus = {
  available: boolean;
  reason: string | null;
  used_last_24h: number;
  max_per_day: number;
  auto: boolean;
  cooldown_hours: number;
};

export type GatewayResult = {
  status: "succeeded" | "unverified" | "failed" | "blocked";
  failed_checks?: string[];
  checks: GatewayCheck[];
  error?: string | null;
};

export type LeadStatus = "new" | "contacted" | "qualified" | "junk" | "converted" | "lost";

export type Lead = {
  id: string;
  client_id: string;
  status: LeadStatus;
  adset: string | null;
  meta_lead_id: string;
  created_time: string | null;
  quality_flags: string[];
  is_junk_suspected: boolean;
  city: string | null;
  name: string | null;
  phone: string | null;
  email: string | null;
  answers?: Record<string, string>;
};

export type Report = { id: string; report_date: string; generated_by: "llm" | "template"; text: string; created_at: string };

export type Execution = {
  id: string;
  client_id: string;
  recommendation_id: string;
  action_type: string;
  request: Record<string, unknown> | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  status: string;
  reconciled: boolean;
  error: string | null;
  executed_at: string;
};

export type AgentRun = {
  id: string;
  client_id: string | null;
  agent: string;
  trigger: string;
  status: string;
  summary: Record<string, unknown> | null;
  error: string | null;
  started_at: string;
  completed_at: string | null;
};

export type AuditEntry = {
  id: string;
  actor_type: string;
  actor_id: string | null;
  event_type: string;
  resource_type: string | null;
  resource_id: string | null;
  details: Record<string, unknown> | null;
  created_at: string;
};

export type MetaConnection = {
  id: string;
  label: string;
  auth_type: string;
  meta_user_id: string;
  meta_user_name: string | null;
  scopes: string[] | null;
  status: "active" | "invalid" | "revoked";
  missing_permissions: string[];
  last_checked_at: string | null;
  created_at: string;
};

export type AdAccount = {
  id: string;
  meta_account_id: string;
  name: string | null;
  currency: string | null;
  timezone: string | null;
  account_status: number | string | null;
  client_id: string | null;
  connection_id: string;
  is_active: boolean;
  last_synced_at: string | null;
};

export type TeamMember = { user_id: string; email: string; full_name: string | null; role: Role; is_active: boolean };

export type Policy = {
  currency: string;
  daily_spend_limit: number | null;
  performance: {
    target_cpl: number;
    max_cpl: number;
    target_qualified_cpl: number | null;
    min_spend_before_action: number;
    min_leads_for_cpl_decision: number;
    evaluation_window_days: number;
    min_reviewed_leads_for_quality: number;
    cpl_spike_percent: number;
    scale_when_cpl_below_target_percent: number;
    pause_when_cpl_above_max_percent: number;
    fatigue_frequency: number;
    fatigue_ctr_drop_percent: number;
    max_junk_rate_percent: number;
  };
  budget: {
    max_increase_percent: number;
    max_decrease_percent: number;
    max_actions_per_day: number;
    cooldown_hours: number;
    min_daily_budget: number;
  };
  leads: { phone_country: string; duplicate_window_days: number; allowed_cities: string[] };
  locations: { enabled: boolean; min_spend_per_location: number; cpl_ratio_to_flag: number; protected_locations: string[] };
  safety: {
    automation_enabled: boolean;
    kill_switch: boolean;
    allow_adset_pause: boolean;
    allow_adset_resume: boolean;
    allow_budget_changes: boolean;
    require_approval: boolean;
  };
};

/** Result of a form action. On failure, non-secret inputs are echoed back so the form can refill them. */
export type ActionState = { ok: boolean; message: string; values?: Record<string, string> } | null;
