import type { DepartmentId, RfpMetadata, RfpReadability, RfpSection, RfpStatus, RfpTicketSummary } from "@/types/rfp";

// API codes are never shown as they are (.agents/rules/no-raw-api-values-in-ui.md).

const STATUS_LABELS: Record<RfpStatus, string> = {
  analyzing: "Analyzing",
  discarded: "Discarded: not an RFP",
  intake_complete: "Analysis ready",
  drafting: "Writing the proposal",
  under_evaluation: "Checking the proposal",
  needs_human_review: "Needs human review",
  waiting_for_approval: "Waiting for approval",
  done: "Final document ready",
};

const BUSY = "border-sky-800 bg-sky-950/60 text-sky-300";
const READY = "border-emerald-800 bg-emerald-950/60 text-emerald-300";

const STATUS_STYLES: Record<RfpStatus, string> = {
  analyzing: BUSY,
  discarded: "border-slate-700 bg-slate-800/60 text-slate-300",
  intake_complete: READY,
  drafting: BUSY,
  under_evaluation: BUSY,
  needs_human_review: "border-amber-800 bg-amber-950/60 text-amber-300",
  waiting_for_approval: "border-amber-800 bg-amber-950/60 text-amber-300",
  done: READY,
};

export type TicketState = Pick<RfpTicketSummary, "status" | "error" | "routing_next">;

/** The API has no status for "every draft passed": the ticket stays under evaluation, in the approval queue. */
function isDraftReady(ticket: TicketState): boolean {
  return ticket.status === "under_evaluation" && ticket.routing_next === "approval_queue";
}

/** A failed job keeps its status in the API, with an error. */
export function ticketBadge(ticket: TicketState): { label: string; style: string } {
  if (ticket.error) {
    const label =
      { analyzing: "Analysis failed", waiting_for_approval: "Rewrite failed" }[ticket.status as string] ??
      "Proposal failed";
    return { label, style: "border-red-900 bg-red-950/50 text-red-300" };
  }
  if (isDraftReady(ticket)) return { label: "Drafts ready for approval", style: READY };
  return {
    label: STATUS_LABELS[ticket.status] ?? "Unknown status",
    style: STATUS_STYLES[ticket.status] ?? STATUS_STYLES.discarded,
  };
}

export function statusLabel(status: RfpStatus): string {
  return STATUS_LABELS[status] ?? "Unknown status";
}

export function isInProgress(ticket: TicketState): boolean {
  if (ticket.error) return false;
  return ticket.status === "analyzing" || isProposalRunning(ticket);
}

/** Keep the page fresh: a job is running, or other owners may be deciding. */
export function shouldPoll(ticket: TicketState): boolean {
  return isInProgress(ticket) || ticket.status === "waiting_for_approval";
}

export function isProposalRunning(ticket: TicketState): boolean {
  return ticket.status === "drafting" || (ticket.status === "under_evaluation" && !isDraftReady(ticket));
}

export const SECTION_LABELS: Record<NonNullable<RfpSection["generation_status"]>, string> = {
  drafting: "Writing",
  under_evaluation: "Being checked",
  passed: "Passed every check",
  needs_human_review: "Provisional: needs human review",
};

export const DEPARTMENT_LABELS: Record<DepartmentId, string> = {
  seleccion: "Talent Selection Operations",
  capacitacion: "Corporate Training",
  soporte: "Customer Support (outsourcing)",
};

export const HQ_LABELS: Record<NonNullable<RfpMetadata["client_hq"]>, string> = {
  Spain: "Spain",
  Miami: "Miami / United States",
};

export const DEADLINE_LABELS: Record<NonNullable<RfpMetadata["deadline_type"]>, string> = {
  proposal_due: "Proposal due",
  service_start: "Service must start by",
};

export const COMPLEXITY_LABELS: Record<RfpReadability["complexity"], string> = {
  low: "Low",
  medium: "Medium",
  high: "High: allow extra time",
};

// Keys of `figures` in data/pipelines/rfp_intake/briefing.py.
export const FIGURE_LABELS: Record<string, string> = {
  roles: "Roles to fill",
  time_to_close: "Hiring timeline",
  role_requirements: "Role requirements",
  program: "Program",
  participants: "Participants",
  duration: "Duration or frequency",
  delivery_format: "Delivery format",
  agents: "Support agents",
  shifts: "Coverage",
  response_sla: "Response time",
  volume: "Contact volume",
  start_date: "Start date",
};

export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
}

export const APPROVAL_LABELS: Record<NonNullable<RfpSection["approval_status"]>, string> = {
  pending: "Waiting for approval",
  approved: "Approved",
  rejected: "Rejected",
  changes_requested: "Changes requested",
};

// Trigger ids of BRIEFING section 7.
export const CONFLICT_LABELS: Record<string, string> = {
  "ttc-vs-training-window": "Training could start before the new hires are in place",
  "support-sla-missing": "The 24-hour response time was missing",
  "currency-mismatch": "A section was not in the client's currency",
};

export const AGENT_LABELS: Record<string, string> = {
  pdf_converter: "Read the PDF",
  readability_meter: "Measured the document",
  classifier: "Decided whether it is an RFP",
  metadata_extractor: "Extracted the client's details",
  intake_orchestrator: "Assigned the departments",
  intake_worker: "Analysed the department's part",
  intake_synthesizer: "Summarised the analysis",
  generator: "Wrote the draft",
  readability_evaluator: "Checked that it is easy to read",
  relevance_evaluator: "Checked that it answers the client",
  compliance_evaluator: "Checked Nexova's rules",
  evaluation_merger: "Put the checks together",
  approval_request: "Asked the owner for approval",
  department_owner: "Decision on the section",
  approval_recorder: "Saved the decision",
  section_reviser: "Rewrote the section",
  conflict_detector: "Looked for conflicts between sections",
  arbitration: "Applied the arbitration rule",
  document_synthesizer: "Wrote the final document",
};

export const OUTCOME_LABELS: Record<string, string> = { ok: "Done", paused: "Waiting", failed: "Failed" };
