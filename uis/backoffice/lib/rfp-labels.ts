import type { DepartmentId, RfpMetadata, RfpReadability, RfpSection, RfpStatus, RfpTicketSummary } from "@/types/rfp";

// API codes are never shown as they are (.agents/rules/no-raw-api-values-in-ui.md).

const STATUS_LABELS: Record<RfpStatus, string> = {
  analyzing: "Analyzing",
  discarded: "Discarded: not an RFP",
  intake_complete: "Analysis ready",
  drafting: "Writing the proposal",
  under_evaluation: "Checking the proposal",
  needs_human_review: "Needs human review",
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
};

export type TicketState = Pick<RfpTicketSummary, "status" | "error" | "routing_next">;

/** The API has no status for "every draft passed": the ticket stays under evaluation, in the approval queue. */
function isDraftReady(ticket: TicketState): boolean {
  return ticket.status === "under_evaluation" && ticket.routing_next === "approval_queue";
}

/** A failed job keeps its status in the API, with an error. */
export function ticketBadge(ticket: TicketState): { label: string; style: string } {
  if (ticket.error) {
    const label = ticket.status === "analyzing" ? "Analysis failed" : "Proposal failed";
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
