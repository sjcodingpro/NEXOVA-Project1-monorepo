"use client";

import { useState } from "react";
import { getRfpTrace } from "@/lib/rfp-api";
import { AGENT_LABELS, DEPARTMENT_LABELS, OUTCOME_LABELS, formatDateTime } from "@/lib/rfp-labels";
import type { RfpTraceEvent } from "@/types/rfp";

/** What each agent did and in what order. Loaded when it's opened. */
export default function RfpTrace({ ticketId }: { ticketId: string }) {
  const [events, setEvents] = useState<RfpTraceEvent[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setError(null);
    try {
      setEvents(await getRfpTrace(ticketId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "The history could not be loaded.");
    }
  }

  return (
    <details className="mt-10 text-sm" onToggle={(e) => e.currentTarget.open && void load()}>
      <summary className="cursor-pointer font-medium uppercase tracking-wide text-slate-400">What happened, step by step</summary>
      {error && <p role="alert" className="mt-3 text-red-300">{error}</p>}
      {!events && !error && <p className="mt-3 text-slate-400">Loading…</p>}
      {events?.length === 0 && <p className="mt-3 text-slate-500">This ticket is older than the step-by-step history.</p>}
      {events && events.length > 0 && (
        <div className="mt-3 overflow-x-auto">
          <table className="min-w-full">
            <thead className="border-b border-slate-800 text-left text-slate-400">
              <tr>
                {["Started", "Step", "Department", "Result", "Took"].map((h) => (
                  <th key={h} className="py-2 pr-4">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {events.map((e, i) => (
                <tr key={i} className="border-b border-slate-900">
                  <td className="py-1.5 pr-4 text-slate-400">{formatDateTime(e.ts)}</td>
                  <td className="py-1.5 pr-4">{AGENT_LABELS[e.agent] ?? "Other step"}</td>
                  <td className="py-1.5 pr-4">{e.department ? (DEPARTMENT_LABELS[e.department] ?? "Other") : "—"}</td>
                  <td className="py-1.5 pr-4">{OUTCOME_LABELS[e.outcome] ?? "Unknown"}</td>
                  <td className="py-1.5 pr-4 text-slate-400">{(e.duration_ms / 1000).toFixed(1)} s</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </details>
  );
}
