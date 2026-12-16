// Pieces shared by the Investigator agent screens (server-safe: no hooks).
import Link from "next/link";
import type { AiDiagnosisBrief, Confidence } from "@/lib/types";
import { Badge } from "./ui";

export const TOOL_LABEL: Record<string, string> = {
  get_daily_trend: "Checked the day-by-day trend",
  get_ad_breakdown: "Compared the ads inside the ad set",
  compare_adsets: "Compared all ad sets of the client",
  get_lead_quality: "Checked lead quality",
  get_change_history: "Checked recent changes",
  get_targeting: "Checked the targeting",
  get_location_breakdown: "Checked results by location",
  submit_diagnosis: "Gave its diagnosis",
};

export function ConfidenceBadge({ confidence }: { confidence: Confidence | null }) {
  if (!confidence) return null;
  return <Badge tone="info">{confidence[0].toUpperCase() + confidence.slice(1)} confidence</Badge>;
}

/** Replace codes such as ADSET_02 with the real names (the AI only ever saw the codes). */
export function withNames(text: string, codes: Record<string, string> | undefined): string {
  if (!codes) return text;
  return text.replace(/\b(?:CLIENT|CAMPAIGN|ADSET|AD)_\d{2,}\b/g, (c) => codes[c] ?? c);
}

/** The AI diagnosis shown on an approval card or advice item. */
export function AiDiagnosisBox({ d }: { d: AiDiagnosisBrief }) {
  return (
    <div className="mt-3 rounded-md border border-accent/30 bg-accent-soft/40 px-3 py-2.5 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">AI diagnosis: {d.root_cause_label ?? "–"}</span>
        <ConfidenceBadge confidence={d.confidence} />
        {d.proposed_by_ai && <span className="text-xs text-muted">This suggestion came from the AI investigation.</span>}
      </div>
      {d.summary && <p className="mt-1 text-muted">{d.summary}</p>}
      {!d.agrees && d.action_label && (
        <p className="mt-1">
          <strong>The AI suggests a different fix:</strong> {d.action_label}. Compare before approving.
        </p>
      )}
      <Link href={`/investigations/${d.id}`} className="mt-1 inline-block text-accent underline">
        See how the AI got there
      </Link>
    </div>
  );
}
