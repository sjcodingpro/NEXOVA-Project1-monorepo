import type { DepartmentId, RfpMetadata, RfpReadability, RfpStatus, RfpTicketSummary } from "@/types/rfp";

// API codes are never shown as they are (.agents/rules/no-raw-api-values-in-ui.md).

const STATUS_LABELS: Record<RfpStatus, string> = {
  analyzing: "Analyzing",
  discarded: "Discarded: not an RFP",
  intake_complete: "Ready for Sales",
};

const STATUS_STYLES: Record<RfpStatus, string> = {
  analyzing: "border-sky-800 bg-sky-950/60 text-sky-300",
  discarded: "border-slate-700 bg-slate-800/60 text-slate-300",
  intake_complete: "border-emerald-800 bg-emerald-950/60 text-emerald-300",
};

/** A failed analysis keeps the "analyzing" status in the API: nothing was decided about the document. */
export function ticketBadge(ticket: Pick<RfpTicketSummary, "status" | "error">): { label: string; style: string } {
  if (ticket.error) return { label: "Analysis failed", style: "border-red-900 bg-red-950/50 text-red-300" };
  return {
    label: STATUS_LABELS[ticket.status] ?? "Unknown status",
    style: STATUS_STYLES[ticket.status] ?? STATUS_STYLES.discarded,
  };
}

export function statusLabel(status: RfpStatus): string {
  return STATUS_LABELS[status] ?? "Unknown status";
}

export function isInProgress(ticket: Pick<RfpTicketSummary, "status" | "error">): boolean {
  return ticket.status === "analyzing" && !ticket.error;
}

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
