import { ticketBadge } from "@/lib/rfp-labels";
import type { RfpTicketSummary } from "@/types/rfp";

export default function RfpStatusBadge({ ticket }: { ticket: Pick<RfpTicketSummary, "status" | "error"> }) {
  const { label, style } = ticketBadge(ticket);
  return (
    <span className={`inline-block whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs ${style}`}>
      {label}
    </span>
  );
}
