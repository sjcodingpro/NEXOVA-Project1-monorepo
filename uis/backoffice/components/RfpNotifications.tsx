"use client";

import { createContext, useContext, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { apiBaseUrl } from "@/lib/api-client";
import { getToken, hasValidToken } from "@/lib/auth";
import { addArrival, readArrival } from "@/lib/rfp-arrivals";
import { HQ_LABELS, formatDateTime } from "@/lib/rfp-labels";
import { type StreamStatus, followEvents } from "@/lib/sse";
import type { RfpTicketCreatedEvent } from "@/types/rfp";

interface RfpArrivals {
  arrivals: RfpTicketCreatedEvent[]; // since this tab was opened, newest first
  connections: number; // goes up each time the stream (re)connects
}

const ArrivalsContext = createContext<RfpArrivals>({ arrivals: [], connections: 0 });

export const useRfpArrivals = () => useContext(ArrivalsContext);

/** Keeps one event stream open while someone is signed in, and shows each new RFP on whatever page is open. */
export default function RfpNotifications({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [signedIn, setSignedIn] = useState(false);
  const [status, setStatus] = useState<StreamStatus | null>(null);
  const [arrivals, setArrivals] = useState<RfpTicketCreatedEvent[]>([]);
  const [connections, setConnections] = useState(0);
  const [dismissed, setDismissed] = useState<ReadonlySet<string>>(new Set());

  useEffect(() => {
    // Checked again on every route change, like NavAuthLinks: a login doesn't reload the page.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setSignedIn(hasValidToken());
  }, [pathname]);

  useEffect(() => {
    if (!signedIn) return;
    const stop = new AbortController();
    void followEvents({
      url: `${apiBaseUrl()}/events/stream`,
      headers: () => ({ Authorization: `Bearer ${getToken() ?? ""}` }),
      signal: stop.signal,
      onStatus: (next) => {
        setStatus(next);
        if (next === "live") setConnections((n) => n + 1);
      },
      onEvent: (event) => {
        const ticket = readArrival(event);
        if (ticket) setArrivals((current) => addArrival(current, ticket));
      },
    });
    return () => {
      stop.abort();
      setStatus(null);
    };
  }, [signedIn]);

  const context = useMemo(() => ({ arrivals, connections }), [arrivals, connections]);
  const shown = arrivals.filter((a) => !dismissed.has(a.ticket_id));
  const dismiss = (ids: string[]) => setDismissed((current) => new Set([...current, ...ids]));

  return (
    <ArrivalsContext.Provider value={context}>
      {children}
      <div className="fixed bottom-4 right-4 z-50 flex max-h-[80vh] w-80 max-w-[calc(100vw-2rem)] flex-col gap-3 overflow-y-auto">
        {(status === "reconnecting" || status === "signed_out") && (
          <p role="status" className="rounded-md border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-300">
            {status === "reconnecting" ? (
              "Live notifications are paused. Reconnecting…"
            ) : (
              <>
                Live notifications stopped because your session ended.{" "}
                <Link href="/login" className="underline">
                  Log in again
                </Link>
              </>
            )}
          </p>
        )}
        {shown.length > 1 && (
          <button
            onClick={() => dismiss(shown.map((a) => a.ticket_id))}
            className="self-end text-xs text-slate-300 underline hover:text-white"
          >
            Dismiss all ({shown.length})
          </button>
        )}
        <div aria-live="polite" className="flex flex-col gap-3">
          {shown.map((ticket) => (
            <NewRfp key={ticket.ticket_id} ticket={ticket} onDismiss={() => dismiss([ticket.ticket_id])} />
          ))}
        </div>
      </div>
    </ArrivalsContext.Provider>
  );
}

function NewRfp({ ticket, onDismiss }: { ticket: RfpTicketCreatedEvent; onDismiss: () => void }) {
  return (
    <article className="rounded-lg border border-violet-500 bg-violet-950 px-4 py-3 text-sm shadow-lg shadow-black/50">
      {/* No status badge: the card stays on screen after the ticket has moved on. */}
      <p className="text-xs font-semibold uppercase tracking-wide text-violet-300">New RFP to process</p>
      <p className="mt-2 text-base font-semibold">{ticket.client_name ?? "Client not stated"}</p>
      <p className="text-violet-200">
        {[ticket.client_hq && HQ_LABELS[ticket.client_hq], formatDateTime(ticket.created_at)].filter(Boolean).join(" · ")}
      </p>
      {!!ticket.services_requested?.length && <p className="mt-1">{ticket.services_requested.join(", ")}</p>}
      <p className="mt-1 break-all text-[11px] text-violet-300">Ticket {ticket.ticket_id}</p>
      <div className="mt-3 flex gap-4">
        <Link href={`/rfp/${ticket.ticket_id}`} onClick={onDismiss} className="font-medium underline">
          Open ticket
        </Link>
        <button onClick={onDismiss} className="text-violet-300 hover:text-white">
          Dismiss
        </button>
      </div>
    </article>
  );
}
