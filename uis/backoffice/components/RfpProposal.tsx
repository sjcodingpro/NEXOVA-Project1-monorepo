import RfpApproval from "@/components/RfpApproval";
import SimpleMarkdown from "@/components/SimpleMarkdown";
import { DEPARTMENT_LABELS, SECTION_LABELS } from "@/lib/rfp-labels";
import type { RfpEvaluation, RfpSection } from "@/types/rfp";

const STYLES: Record<NonNullable<RfpSection["generation_status"]>, string> = {
  drafting: "text-sky-300",
  under_evaluation: "text-sky-300",
  passed: "text-emerald-300",
  needs_human_review: "text-amber-300",
};

/** Each department's draft, what the automatic checks said about it, and its owner's decision. */
export default function RfpProposal({
  ticketId,
  sections,
  onDecided,
}: {
  ticketId: string;
  sections: RfpSection[];
  onDecided: () => Promise<void>;
}) {
  const started = sections.filter((s) => s.generation_status);
  if (started.length === 0) return null;
  const provisional = started.filter(
    (s) => s.generation_status === "needs_human_review" && s.approval_status !== "approved",
  );
  return (
    <section className="mt-8">
      <h2 className="mb-3 text-sm font-medium uppercase tracking-wide text-slate-400">Proposal drafts</h2>
      {provisional.length > 0 && (
        <p className="mb-4 rounded-lg border border-amber-900/60 bg-amber-950/20 px-5 py-4 text-sm text-amber-200">
          Don&apos;t send this to the client yet. The automatic checks still fail in:{" "}
          {provisional.map((s) => DEPARTMENT_LABELS[s.department_id] ?? "Other department").join(", ")}.
        </p>
      )}
      <div className="space-y-4">
        {started.map((section) => (
          <article
            key={section.department_id}
            className="rounded-lg border border-slate-800 bg-slate-900/50 px-5 py-4 text-sm"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="text-base font-semibold">{DEPARTMENT_LABELS[section.department_id] ?? "Other department"}</h3>
              <span className={STYLES[section.generation_status!] ?? "text-slate-400"}>
                {SECTION_LABELS[section.generation_status!] ?? "Unknown status"}
              </span>
            </div>
            <RfpApproval key={section.revisions ?? 0} ticketId={ticketId} section={section} onDecided={onDecided} />
            {section.evaluation_results && <Checks evaluation={section.evaluation_results} />}
            {section.draft_content && (
              <details className="mt-3" open={section.approval_status !== "approved"}>
                <summary className="cursor-pointer text-slate-400">Draft</summary>
                <SimpleMarkdown text={section.draft_content} />
              </details>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}

function Checks({ evaluation: e }: { evaluation: RfpEvaluation }) {
  const readability =
    e.readability.score === null ? ["The section is too short."] : [`School grade ${e.readability.score}: hard to read.`];
  const checks: [string, boolean, string[]][] = [
    ["Easy to read", e.readability.pass, readability],
    ["Answers the client", e.relevance.pass, e.relevance.missing_aspects],
    ["Follows Nexova's rules", e.compliance.pass, e.compliance.violations],
  ];
  return (
    <div className="mt-3">
      <ul className="space-y-1">
        {checks.map(([label, passed, problems]) => (
          <li key={label}>
            <span className={passed ? "text-emerald-300" : "text-amber-300"}>
              {label}: {passed ? "yes" : "no"}
            </span>
            {!passed && (
              <ul className="list-disc pl-6 text-slate-300">
                {problems.map((problem) => (
                  <li key={problem}>{problem}</li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-slate-500">
        {e.iterations === 1 ? "Written once" : `Written ${e.iterations} times`} before this result.
      </p>
    </div>
  );
}
