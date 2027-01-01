"use client";

import { useState } from "react";
import { decideRfpSection } from "@/lib/rfp-api";
import { APPROVAL_LABELS, CONFLICT_LABELS, formatDateTime } from "@/lib/rfp-labels";
import type { RfpAction, RfpSection } from "@/types/rfp";

/** The owner's decision on one section: what it commits Nexova to, and the three answers. */
export default function RfpApproval({
  ticketId,
  section,
  onDecided,
}: {
  ticketId: string;
  section: RfpSection;
  onDecided: () => Promise<void>;
}) {
  const [asking, setAsking] = useState<"request_changes" | "reject" | null>(null);
  const [reason, setReason] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const waiting = section.actions.length > 0;
  if (!waiting && !section.busy && !section.approver && section.approval_status !== "rejected") return null;
  const canRewrite = section.actions.includes("request_changes");

  async function decide(decision: RfpAction) {
    setSending(true);
    setError(null);
    try {
      await decideRfpSection(ticketId, section.department_id, {
        decision,
        revision: section.revisions ?? 0,
        ...(decision === "request_changes" && { requested_changes: reason }),
        ...(decision === "reject" && { comment: reason }),
      });
      setAsking(null);
      setReason("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "The decision could not be saved.");
    } finally {
      await onDecided();
      setSending(false);
    }
  }

  const last = section.last_decision;
  return (
    <div className="mt-3 rounded-md border border-slate-700 bg-slate-950/40 px-4 py-3">
      <p className="font-medium">
        {section.busy
          ? "Applying a decision…"
          : section.approval_status === "approved" && section.approved_at
            ? `${APPROVAL_LABELS.approved} by ${section.approver}, ${formatDateTime(section.approved_at)}`
            : `${section.approval_status ? APPROVAL_LABELS[section.approval_status] : "Waiting"}: ${section.owner}`}
      </p>
      {section.commitments && waiting && <Commitments section={section} />}
      {last && last.decision !== "approve" && (
        <p className="mt-2 text-slate-400">
          {last.conflict_id
            ? `Rewritten by arbitration: ${CONFLICT_LABELS[last.conflict_id] ?? "conflict between sections"}.`
            : `${last.decision === "reject" ? "Rejected" : "Changes requested"}: ${last.requested_changes ?? last.comment}`}
        </p>
      )}

      {waiting && !section.can_decide && (
        <p className="mt-2 text-slate-400">Only {section.owner}&apos;s account can decide on this section.</p>
      )}
      {section.can_decide && !asking && (
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            onClick={() => void decide("approve")}
            disabled={sending}
            className="rounded-md bg-emerald-700 px-3 py-1.5 text-white hover:bg-emerald-600 disabled:opacity-50"
          >
            {sending ? "Saving…" : "Approve"}
          </button>
          {canRewrite && (
            <button onClick={() => setAsking("request_changes")} disabled={sending} className={SECONDARY}>
              Request changes
            </button>
          )}
          <button onClick={() => setAsking("reject")} disabled={sending} className={SECONDARY}>
            {canRewrite ? "Reject and start over" : "Reject for good"}
          </button>
        </div>
      )}
      {section.can_decide && asking && (
        <form
          className="mt-3"
          onSubmit={(e) => {
            e.preventDefault();
            void decide(asking);
          }}
        >
          <label htmlFor={`reason-${section.department_id}`} className="block text-slate-300">
            {asking === "reject" ? "Why is it rejected?" : "What has to change?"}
          </label>
          <textarea
            id={`reason-${section.department_id}`}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            maxLength={2000}
            rows={3}
            required
            className="mt-1 w-full rounded-md border border-slate-700 bg-slate-900 px-3 py-2"
          />
          <div className="mt-2 flex gap-2">
            <button
              type="submit"
              disabled={sending || !reason.trim()}
              className="rounded-md bg-sky-600 px-3 py-1.5 text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {sending ? "Sending…" : "Send"}
            </button>
            <button type="button" onClick={() => setAsking(null)} className={SECONDARY}>
              Cancel
            </button>
          </div>
        </form>
      )}
      {error && (
        <p role="alert" className="mt-2 text-red-300">
          {error}
        </p>
      )}
    </div>
  );
}

const SECONDARY = "rounded-md border border-slate-700 px-3 py-1.5 hover:bg-slate-800 disabled:opacity-50";

function Commitments({ section }: { section: RfpSection }) {
  const c = section.commitments!;
  const rows: [string, string | null][] = [["Currency", c.currencies.join(", ") || "Not stated"]];
  if (section.department_id === "seleccion") {
    rows.push(["Roles closed in", c.last_close_days ? `${c.last_close_days} business days` : "Not stated"]);
  }
  if (section.department_id === "capacitacion") {
    const start = c.training_start_days ? `${c.training_start_days} business days after signing` : null;
    rows.push(["Training starts", [c.starts_after_selection && "After the hires", start].filter(Boolean).join(", ") || "Not stated"]);
  }
  if (section.department_id === "soporte") {
    rows.push(["Response time", c.response_sla_hours ? `${c.response_sla_hours} hours` : "Not stated"]);
    rows.push(["Agents", c.support_agents ? String(c.support_agents) : "Not stated"]);
  }
  return (
    <dl className="mt-2 flex flex-wrap gap-x-8 gap-y-1">
      {rows.map(([label, value]) => (
        <div key={label} className="flex gap-2">
          <dt className="text-slate-400">{label}:</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}
