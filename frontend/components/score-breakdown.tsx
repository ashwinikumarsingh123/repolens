import { CheckCircle2, CircleAlert } from "lucide-react";
import type { Finding, Hotspot, ScoreCategory } from "@/lib/api";

function categoryLabel(value: string) {
  return value.replace(/[_-]+/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export default function ScoreBreakdown({ breakdown }: { breakdown: Record<string, ScoreCategory> }) {
  const entries = Object.entries(breakdown);
  if (entries.length === 0)
    return <p className="text-sm text-slate-400">No score categories were returned.</p>;
  return (
    <div className="space-y-5">
      {entries.map(([key, category]) => {
        const percent =
          category.max_score > 0
            ? Math.max(0, Math.min(100, (category.score / category.max_score) * 100))
            : 0;
        return (
          <div key={key}>
            <div className="flex items-center justify-between gap-4 text-sm">
              <span className="font-medium text-slate-200">{category.name || categoryLabel(key)}</span>
              <span className="font-mono text-xs text-slate-400">
                {category.score} / {category.max_score}
              </span>
            </div>
            <div className="mt-2 h-2 rounded-full bg-slate-800">
              <div
                className={`h-full rounded-full ${percent >= 75 ? "bg-emerald-300" : percent >= 50 ? "bg-cyan-300" : "bg-amber-300"}`}
                style={{ width: `${percent}%` }}
              />
            </div>
            {category.notes.length > 0 && (
              <div className="mt-2 space-y-1.5">
                {category.notes.map((note, index) => (
                  <p key={index} className="flex gap-2 text-xs leading-5 text-slate-500">
                    <CheckCircle2 size={14} className="mt-0.5 shrink-0 text-slate-600" />
                    {note}
                  </p>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

type Item = string | Finding | Hotspot;

function FindingContent({ item }: { item: Item }) {
  if (typeof item === "string") return item;

  if ("title" in item) {
    return (
      <>
        <p className="font-medium text-slate-200">{item.title}</p>
        <p className="mt-1 text-xs leading-5">{item.detail}</p>
        {item.target_path && <p className="mt-1 font-mono text-xs text-cyan-300">{item.target_path}</p>}
      </>
    );
  }

  return (
    <>
      <p className="flex justify-between gap-2">
        <span className="font-mono text-slate-200">{item.name}</span>
        <span className="shrink-0 text-xs text-amber-300">Complexity {item.complexity}</span>
      </p>
      <p className="font-mono text-xs">
        {item.path}:{item.start_line}–{item.end_line}
      </p>
    </>
  );
}

export function FindingsList({
  title,
  items,
  tone = "neutral",
}: {
  title: string;
  items: Item[];
  tone?: "neutral" | "risk";
}) {
  return (
    <div className="min-w-0">
      <h3 className="mb-3 flex items-center gap-2 text-sm font-medium text-slate-200">
        {tone === "risk" ? (
          <CircleAlert size={15} className="text-amber-300" />
        ) : (
          <CheckCircle2 size={15} className="text-cyan-300" />
        )}
        {title}
      </h3>
      {items.length === 0 ? (
        <p className="text-xs text-slate-400">None reported.</p>
      ) : (
        <ul className="space-y-3">
          {items.map((item, index) => (
            <li key={index} className="text-sm leading-6 text-slate-400 [overflow-wrap:anywhere]">
              <FindingContent item={item} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
