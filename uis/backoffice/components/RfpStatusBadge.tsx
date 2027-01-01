import { type TicketState, ticketBadge } from "@/lib/rfp-labels";

export default function RfpStatusBadge({ ticket }: { ticket: TicketState }) {
  const { label, style } = ticketBadge(ticket);
  return (
    <span className={`inline-block whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs ${style}`}>
      {label}
    </span>
  );
}
