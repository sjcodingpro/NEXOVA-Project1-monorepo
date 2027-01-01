"use client";

import { useCallback, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import RfpFinalDocument from "@/components/RfpFinalDocument";
import RfpProposal from "@/components/RfpProposal";
import RfpStatusBadge from "@/components/RfpStatusBadge";
import RfpTrace from "@/components/RfpTrace";
import { getRfpTicket, openRfpApprovals, retryRfpTicket, startRfpProposal } from "@/lib/rfp-api";
import {
  COMPLEXITY_LABELS,
  CONFLICT_LABELS,
  DEADLINE_LABELS,
  DEPARTMENT_LABELS,
  FIGURE_LABELS,
  HQ_LABELS,
  formatDateTime,
  isInProgress,
  isProposalRunning,
  shouldPoll,
  statusLabel,
} from "@/lib/rfp-labels";
import { usePolling } from "@/lib/usePolling";
import type { RfpMetadata, RfpTicketDetail } from "@/types/rfp";

export default function RfpTicketPage() {
  const { ticketId } = useParams<{ ticketId: string }>();
  const load = useCallback(() => getRfpTicket(ticketId), [ticketId]);
  const { data: ticket, error, refresh } = usePolling(load, shouldPoll);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);

  async function start(job: (id: string) => Promise<unknown>) {
    setStarting(true);
    setStartError(null);
    try {
      await job(ticketId);
    } catch (err) {
      setStartError(err instanceof Error ? err.message : "The process could not be started.");
    } finally {
      await refresh();
      setStarting(false);
    }
  }

  return (
    <div className="max-w-5xl mx-auto px-6 py-10">
      <Link href="/rfp" className="text-sm text-slate-400 hover:text-slate-200">
        &larr; All RFPs
      </Link>
      {error && (
        <div className="mt-4 flex items-center justify-between rounded-md border border-red-900 bg-red-950/50 px-4 py-3 text-sm text-red-300">
          <span>{error}</span>
          <button onClick={() => void refresh()} className="ml-4 underline">
            Retry
          </button>
        </div>
      )}
      {!ticket && !error && <p className="mt-4 text-sm text-slate-400">Loading ticket…</p>}
      {ticket && (
        <>
          <div className="mt-4 flex flex-wrap items-center gap-3" aria-live="polite">
            <h1 className="text-2xl font-semibold">{ticket.client_name ?? ticket.original_filename}</h1>
            <RfpStatusBadge ticket={ticket} />
          </div>
          <p className="mt-2 text-xs text-slate-500">
            {ticket.original_filename}
            {ticket.status_history.map((e) => ` · ${statusLabel(e.status)} ${formatDateTime(e.at)}`)}
          </p>

          {isInProgress(ticket) && (
            <p className="mt-6 text-sm text-slate-400">
              {isProposalRunning(ticket)
                ? "The proposal is being written and checked."
                : "The document is being analyzed."}{" "}
              This can take a few minutes, and this page updates by itself.
            </p>
          )}
          {ticket.error && (
            <div role="alert" className="mt-6 rounded-lg border border-red-900 bg-red-950/40 px-5 py-4 text-sm text-red-200">
              <p>{ticket.error}</p>
              {startError && startError !== ticket.error && <p className="mt-1">{startError}</p>}
              <button
                onClick={() => void start(retryRfpTicket)}
                disabled={starting}
                className="mt-3 underline disabled:opacity-50"
              >
                {starting ? "Starting…" : "Try again"}
              </button>
            </div>
          )}
          {ticket.status === "discarded" && ticket.classifier_result && (
            <div className="mt-6 rounded-lg border border-slate-800 bg-slate-900/50 px-5 py-4 text-sm">
              <p className="font-medium">This document is not a request for a Nexova proposal</p>
              <p className="mt-1 text-slate-300">{ticket.classifier_result.reason}</p>
              <p className="mt-2 text-xs text-slate-500">
                Confidence: {Math.round(ticket.classifier_result.confidence * 100)}%. No department was involved.
              </p>
            </div>
          )}
          {ticket.status === "done" && <RfpFinalDocument ticketId={ticketId} />}
          {(ticket.status === "intake_complete" || ticket.routing_next === "approval_queue") && !ticket.error && (
            <div className="mt-6 text-sm">
              <button
                onClick={() => void start(ticket.status === "intake_complete" ? startRfpProposal : openRfpApprovals)}
                disabled={starting}
                className="rounded-lg bg-sky-600 px-4 py-2 font-medium text-white hover:bg-sky-500 disabled:opacity-50"
              >
                {starting
                  ? "Starting…"
                  : ticket.status === "intake_complete"
                    ? "Write the proposal"
                    : "Send to the department owners"}
              </button>
              {startError && <p role="alert" className="mt-2 text-red-300">{startError}</p>}
            </div>
          )}
          {ticket.arbitrations.length > 0 && (
            <div className="mt-6 rounded-lg border border-slate-800 bg-slate-900/50 px-5 py-4 text-sm">
              <h2 className="font-medium">Conflicts between departments</h2>
              <ul className="mt-2 list-disc space-y-1 pl-4 text-slate-300">
                {ticket.arbitrations.map((a) => (
                  <li key={`${a.conflict_id}-${a.at}`}>
                    {CONFLICT_LABELS[a.conflict_id] ?? "Conflict"}. {a.resolution} Arbiter: {a.arbiter}.
                  </li>
                ))}
              </ul>
            </div>
          )}
          <RfpProposal ticketId={ticketId} sections={ticket.sections} onDecided={refresh} />
          {ticket.synthesis && <Result ticket={ticket} synthesis={ticket.synthesis} />}
          <RfpTrace ticketId={ticketId} />
        </>
      )}
    </div>
  );
}

function Result({ ticket, synthesis }: { ticket: RfpTicketDetail; synthesis: NonNullable<RfpTicketDetail["synthesis"]> }) {
  return (
    <>
      <p className="mt-6 max-w-3xl leading-relaxed">{synthesis.summary}</p>

      <Notes title="Ask the client" items={synthesis.client_questions} />
      <Notes title="Contradictions to settle" items={synthesis.contradictions} />
      <Notes title="Requested, but not a Nexova service" items={synthesis.unmapped_requests} />

      <h2 className="mt-10 mb-3 text-sm font-medium uppercase tracking-wide text-slate-400">What each department must provide</h2>
      <div className="space-y-4">
        {synthesis.by_department.map((item) => {
          const section = ticket.sections.find((s) => s.department_id === item.department);
          return (
            <article key={item.department} className="rounded-lg border border-slate-800 bg-slate-900/50 px-5 py-4 text-sm">
              <h3 className="text-base font-semibold">{DEPARTMENT_LABELS[item.department] ?? "Other department"}</h3>
              <p className="text-slate-400">Ask: {item.contact}</p>
              <div className="mt-4 grid gap-6 sm:grid-cols-2">
                <List title="Needed for the proposal" items={item.needs} />
                <List title="What the client asked for" items={section?.key_aspects ?? []} />
                <List title="Still to clarify" items={item.open_questions} />
                {section && (
                  <div>
                    <h4 className="mb-2 text-xs uppercase tracking-wide text-slate-500">Stated in the RFP</h4>
                    <dl className="space-y-1">
                      {Object.entries(section.figures).map(([key, value]) => (
                        <div key={key} className="flex justify-between gap-4">
                          <dt className="text-slate-400">{FIGURE_LABELS[key] ?? "Other"}</dt>
                          <dd className={value ? "text-right" : "text-right text-slate-500"}>{value ?? "Not stated"}</dd>
                        </div>
                      ))}
                    </dl>
                  </div>
                )}
              </div>
            </article>
          );
        })}
      </div>

      {ticket.metadata && <Metadata metadata={ticket.metadata} />}
    </>
  );
}

function List({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div>
      <h4 className="mb-2 text-xs uppercase tracking-wide text-slate-500">{title}</h4>
      <ul className="list-disc space-y-1 pl-4">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

function Notes({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div className="mt-6 rounded-lg border border-amber-900/60 bg-amber-950/20 px-5 py-4 text-sm">
      <List title={title} items={items} />
    </div>
  );
}

function Metadata({ metadata }: { metadata: RfpMetadata }) {
  const r = metadata.readability;
  const rows: [string, string | null | undefined][] = [
    ["Headquarters", metadata.client_hq && [metadata.client_location, HQ_LABELS[metadata.client_hq]].filter(Boolean).join(", ")],
    ["Quote in", metadata.currency],
    [metadata.deadline_type ? DEADLINE_LABELS[metadata.deadline_type] : "Deadline", metadata.deadline],
    ["Budget", metadata.budget_range],
    ["Services", metadata.services_requested?.join(", ")],
    ["Scope", metadata.scope],
    ["Client contact", metadata.client_contact],
    ["Client reference", metadata.client_reference],
    ["Processing effort", r && COMPLEXITY_LABELS[r.complexity]],
    ["Length", r && `${r.word_count} words, about ${r.estimated_tokens} tokens`],
    [
      "Readability",
      r && (r.note ?? `Flesch-Kincaid grade ${r.flesch_kincaid_grade}, Gunning Fog ${r.gunning_fog}`),
    ],
  ];
  return (
    <section className="mt-10">
      <h2 className="mb-3 text-sm font-medium uppercase tracking-wide text-slate-400">RFP details</h2>
      <dl className="divide-y divide-slate-900 text-sm">
        {rows.map(([label, value]) => (
          <div key={label} className="grid gap-1 py-2 sm:grid-cols-4">
            <dt className="text-slate-400">{label}</dt>
            <dd className={`sm:col-span-3 ${value ? "" : "text-slate-500"}`}>{value || "Not stated"}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
