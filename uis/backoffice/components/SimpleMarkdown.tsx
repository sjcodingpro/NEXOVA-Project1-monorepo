import type { ReactNode } from "react";

/** The Markdown the proposal agents write: headings, bullets, bold and paragraphs. Everything else is shown
 *  as plain text, and never as HTML. */
export default function SimpleMarkdown({ text }: { text: string }) {
  return (
    <div className="space-y-1.5 leading-relaxed">
      {text.split("\n").map((line, i) => {
        if (!line.trim()) return null;
        const heading = line.match(/^#{1,6}\s+(.*)$/);
        if (heading) {
          return (
            <h4 key={i} className={`pt-3 font-semibold ${line.startsWith("# ") ? "text-lg" : line.startsWith("## ") ? "text-base" : ""}`}>
              {inline(heading[1])}
            </h4>
          );
        }
        const bullet = line.match(/^(\s*)(?:[-*+]|(\d+[.)]))\s+(.*)$/);
        if (bullet) {
          return (
            <div key={i} className={`flex gap-2 ${bullet[1].length >= 2 ? "pl-8" : "pl-3"}`}>
              <span className="text-slate-500">{bullet[2] ?? "•"}</span>
              <span>{inline(bullet[3])}</span>
            </div>
          );
        }
        return <p key={i}>{inline(line)}</p>;
      })}
    </div>
  );
}

function inline(text: string): ReactNode[] {
  return text
    .split(/\*\*(.+?)\*\*/)
    .map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : part));
}
