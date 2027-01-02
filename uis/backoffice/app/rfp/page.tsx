"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";
import Link from "next/link";
import RfpStatusBadge from "@/components/RfpStatusBadge";
import { useRfpArrivals } from "@/components/RfpNotifications";
import { withArrivals } from "@/lib/rfp-arrivals";
import { listRfpTickets, uploadRfp } from "@/lib/rfp-api";
import { formatDateTime, isInProgress } from "@/lib/rfp-labels";
import { usePolling } from "@/lib/usePolling";
import type { RfpTicketSummary } from "@/types/rfp";

const MAX_BYTES = 10 * 1024 * 1024; // same limit as the API

const anyInProgress = (tickets: RfpTicketSummary[]) => tickets.some(isInProgress);

export default function RfpIntakePage() {
  const { data: tickets, error, refresh, update } = usePolling(listRfpTickets, anyInProgress);
  const { arrivals, connections } = useRfpArrivals();
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    // A new RFP appears from its event alone, without loading the list again.
    update((current) => withArrivals(current, arrivals));
  }, [arrivals, update]);

  useEffect(() => {
    // The stream was down until now: whatever changed meanwhile is in the list.
    if (connections > 0) void refresh();
  }, [connections, refresh]);

  function choose(next: File | null) {
    setUploadError(next && next.size > MAX_BYTES ? "The PDF is larger than 10 MB." : null);
    setFile(next);
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!file || uploading) return;
    setUploading(true);
    setUploadError(null);
    try {
      await uploadRfp(file);
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "The RFP could not be uploaded.");
    } finally {
      setUploading(false);
      setFile(null);
      if (input.current) input.current.value = "";
      void refresh();
    }
  }

  return (
    <div className="max-w-5xl mx-auto px-6 py-10">
      <h1 className="text-2xl font-semibold">RFP Intake</h1>
      <p className="text-slate-400 text-sm mt-2 max-w-xl">
        Upload a client&apos;s request for proposal. Each PDF opens a ticket, and its analysis shows what
        Selection, Training or Support must provide and who to ask.
      </p>

      <form
        onSubmit={onSubmit}
        className="mt-6 flex flex-wrap items-end gap-4 rounded-lg border border-slate-800 bg-slate-900/50 px-5 py-4"
      >
        <div>
          <label htmlFor="rfp-file" className="block text-xs uppercase tracking-wide text-slate-400 mb-2">
            RFP document (PDF, up to 10 MB)
          </label>
          <input
            id="rfp-file"
            ref={input}
            type="file"
            accept="application/pdf,.pdf"
            disabled={uploading}
            onChange={(e) => choose(e.target.files?.[0] ?? null)}
            className="text-sm text-slate-300 file:mr-3 file:rounded-md file:border-0 file:bg-slate-800 file:px-3 file:py-2 file:text-sm file:text-slate-100 hover:file:bg-slate-700"
          />
        </div>
        <button
          type="submit"
          disabled={!file || file.size > MAX_BYTES || uploading}
          className="rounded-lg bg-sky-600 px-4 py-2 text-sm font-medium text-white hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {uploading ? "Uploading…" : "Upload RFP"}
        </button>
      </form>
      {uploadError && (
        <p role="alert" className="mt-3 rounded-md border border-red-900 bg-red-950/50 px-4 py-3 text-sm text-red-300">
          {uploadError}
        </p>
      )}

      <section className="mt-10">
        <h2 className="text-sm font-medium text-slate-400 uppercase tracking-wide mb-3">Tickets</h2>
        {error && (
          <div className="mb-3 flex items-center justify-between rounded-md border border-red-900 bg-red-950/50 px-4 py-3 text-sm text-red-300">
            <span>{error}</span>
            <button onClick={() => void refresh()} className="ml-4 underline">
              Retry
            </button>
          </div>
        )}
        {!tickets && !error && <p className="text-sm text-slate-400">Loading tickets…</p>}
        {tickets?.length === 0 && <p className="text-sm text-slate-500">No RFPs have been uploaded yet.</p>}
        {tickets && tickets.length > 0 && (
          <div className="overflow-x-auto" aria-live="polite">
            <table className="min-w-full text-sm">
              <thead className="border-b border-slate-800 text-left text-slate-400">
                <tr>
                  <th className="py-2 pr-4">Document</th>
                  <th className="py-2 pr-4">Client</th>
                  <th className="py-2 pr-4">Uploaded</th>
                  <th className="py-2 pr-4">Status</th>
                </tr>
              </thead>
              <tbody>
                {tickets.map((ticket) => (
                  <tr key={ticket.ticket_id} className="border-b border-slate-900">
                    <td className="py-3 pr-4">
                      <Link href={`/rfp/${ticket.ticket_id}`} className="text-sky-400 hover:text-sky-300">
                        {ticket.original_filename}
                      </Link>
                    </td>
                    <td className="py-3 pr-4">{ticket.client_name ?? "—"}</td>
                    <td className="py-3 pr-4 text-slate-400">{formatDateTime(ticket.created_at)}</td>
                    <td className="py-3 pr-4">
                      <RfpStatusBadge ticket={ticket} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
