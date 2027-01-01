import { apiFetch } from "@/lib/api-client";
import type {
  DepartmentId,
  RfpAction,
  RfpDocument,
  RfpTicketCreated,
  RfpTicketDetail,
  RfpTicketSummary,
  RfpTraceEvent,
} from "@/types/rfp";

/** Creates one ticket. Returns as soon as the PDF is stored; the analysis runs in the background. */
export function uploadRfp(file: File): Promise<RfpTicketCreated> {
  const body = new FormData();
  body.append("file", file);
  return apiFetch<RfpTicketCreated>("/rfp/tickets", { method: "POST", body });
}

export function listRfpTickets(): Promise<RfpTicketSummary[]> {
  return apiFetch<RfpTicketSummary[]>("/rfp/tickets");
}

export function getRfpTicket(ticketId: string): Promise<RfpTicketDetail> {
  return apiFetch<RfpTicketDetail>(`/rfp/tickets/${encodeURIComponent(ticketId)}`);
}

/** Starts the proposal drafts of a ticket that is ready. New tickets start by themselves. */
export function startRfpProposal(ticketId: string): Promise<RfpTicketCreated> {
  return apiFetch<RfpTicketCreated>(`/rfp/tickets/${encodeURIComponent(ticketId)}/proposal`, { method: "POST" });
}

export function retryRfpTicket(ticketId: string): Promise<RfpTicketCreated> {
  return apiFetch<RfpTicketCreated>(`/rfp/tickets/${encodeURIComponent(ticketId)}/retry`, { method: "POST" });
}

/** Sends the drafts to their owners. New tickets do it by themselves. */
export function openRfpApprovals(ticketId: string): Promise<RfpTicketCreated> {
  return apiFetch<RfpTicketCreated>(`/rfp/tickets/${encodeURIComponent(ticketId)}/approvals`, { method: "POST" });
}

export function decideRfpSection(
  ticketId: string,
  department: DepartmentId,
  body: { decision: RfpAction; revision: number; comment?: string; requested_changes?: string },
): Promise<RfpTicketCreated> {
  return apiFetch<RfpTicketCreated>(`/rfp/tickets/${encodeURIComponent(ticketId)}/sections/${department}/decision`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function getRfpDocument(ticketId: string): Promise<RfpDocument> {
  return apiFetch<RfpDocument>(`/rfp/tickets/${encodeURIComponent(ticketId)}/document`);
}

export function getRfpTrace(ticketId: string): Promise<RfpTraceEvent[]> {
  return apiFetch<RfpTraceEvent[]>(`/rfp/tickets/${encodeURIComponent(ticketId)}/trace`);
}
