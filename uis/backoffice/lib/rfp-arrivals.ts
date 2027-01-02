import type { RfpTicketCreatedEvent, RfpTicketSummary } from "@/types/rfp";
import type { SseEvent } from "@/lib/sse";

export const RFP_TICKET_CREATED = "rfp_ticket_created";

/** The ticket of an event, or null if it is another kind of event or can't be read. */
export function readArrival({ event, data }: SseEvent): RfpTicketCreatedEvent | null {
  if (event !== RFP_TICKET_CREATED) return null;
  try {
    const ticket = JSON.parse(data) as RfpTicketCreatedEvent;
    return ticket.ticket_id ? ticket : null;
  } catch {
    return null;
  }
}

/** Newest first, each ticket once. Returns the same list if the ticket was already there. */
export function addArrival(arrivals: RfpTicketCreatedEvent[], ticket: RfpTicketCreatedEvent): RfpTicketCreatedEvent[] {
  return arrivals.some((a) => a.ticket_id === ticket.ticket_id) ? arrivals : [ticket, ...arrivals];
}

/** Adds the tickets that the list doesn't have yet. The event has no file name: the next refresh fills it in. */
export function withArrivals(tickets: RfpTicketSummary[], arrivals: RfpTicketCreatedEvent[]): RfpTicketSummary[] {
  const known = new Set(tickets.map((t) => t.ticket_id));
  const added = arrivals
    .filter((a) => !known.has(a.ticket_id))
    .map((a) => ({
      ticket_id: a.ticket_id,
      status: a.status,
      original_filename: "New RFP",
      client_name: a.client_name,
      error: null,
      routing_next: null,
      created_at: a.created_at,
      updated_at: a.created_at,
    }));
  return added.length ? [...added, ...tickets] : tickets;
}
