"use client";

import { useEffect, useState } from "react";
import SimpleMarkdown from "@/components/SimpleMarkdown";
import { getRfpDocument } from "@/lib/rfp-api";
import { DEPARTMENT_LABELS, formatDateTime } from "@/lib/rfp-labels";
import type { RfpDocument } from "@/types/rfp";

export default function RfpFinalDocument({ ticketId }: { ticketId: string }) {
  const [document_, setDocument] = useState<RfpDocument | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getRfpDocument(ticketId)
      .then(setDocument)
      .catch((err) => setError(err instanceof Error ? err.message : "The document could not be loaded."));
  }, [ticketId]);

  function download() {
    const url = URL.createObjectURL(new Blob([document_!.content], { type: "text/markdown" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `proposal-${ticketId}.md`;
    link.click();
    URL.revokeObjectURL(url);
  }

  if (error) return <p role="alert" className="mt-6 text-sm text-red-300">{error}</p>;
  if (!document_) return <p className="mt-6 text-sm text-slate-400">Loading the final document…</p>;
  return (
    <section className="mt-6 rounded-lg border border-emerald-900 bg-emerald-950/20 px-5 py-4 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-base font-semibold">Final document</h2>
        <button onClick={download} className="rounded-md bg-sky-600 px-3 py-1.5 text-white hover:bg-sky-500">
          Download
        </button>
      </div>
      <ul className="mt-2 text-slate-400">
        {document_.sections.map((s) => (
          <li key={s.department}>
            {DEPARTMENT_LABELS[s.department] ?? "Other department"}: approved by {s.approver},{" "}
            {formatDateTime(s.approved_at)}
          </li>
        ))}
      </ul>
      <details className="mt-3">
        <summary className="cursor-pointer text-slate-300">Read it</summary>
        <SimpleMarkdown text={document_.content} />
      </details>
    </section>
  );
}
