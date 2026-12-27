"use client";

import { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, Search, ShieldCheck, ShieldX } from "lucide-react";
import type { FileMetric } from "@/lib/api";

type SortKey =
  "path" | "language" | "loc" | "function_count" | "avg_complexity" | "max_complexity" | "has_tests_flag";

function SortButton({
  label,
  value,
  active,
  ascending,
  onSort,
  className = "",
}: {
  label: string;
  value: SortKey;
  active: boolean;
  ascending: boolean;
  onSort: (key: SortKey) => void;
  className?: string;
}) {
  return (
    <button
      onClick={() => onSort(value)}
      className={`inline-flex items-center gap-1 text-left text-[11px] font-medium uppercase tracking-[0.12em] ${active ? "text-cyan-300" : "text-slate-400"} ${className}`}
    >
      {label}
      {active && (ascending ? <ArrowUp size={12} /> : <ArrowDown size={12} />)}
    </button>
  );
}

export default function FileTable({ files }: { files: FileMetric[] }) {
  const [query, setQuery] = useState("");
  const [sortKey, setSortKey] = useState<SortKey>("loc");
  const [ascending, setAscending] = useState(false);
  const filtered = useMemo(() => {
    const normalized = query.toLowerCase().trim();
    return files
      .filter((file) => !normalized || `${file.path} ${file.language}`.toLowerCase().includes(normalized))
      .sort((a, b) => {
        const left = a[sortKey];
        const right = b[sortKey];
        const result =
          typeof left === "string" && typeof right === "string"
            ? left.localeCompare(right)
            : Number(left) - Number(right);
        return ascending ? result : -result;
      });
  }, [files, query, sortKey, ascending]);

  function changeSort(key: SortKey) {
    if (key === sortKey) setAscending((value) => !value);
    else {
      setSortKey(key);
      setAscending(key === "path" || key === "language");
    }
  }

  return (
    <div>
      <div className="mb-4 flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <p className="text-sm text-slate-400">
          {filtered.length} of {files.length} files
        </p>
        <div className="flex items-center gap-2 rounded-xl border border-line bg-ink/50 px-3 py-2 focus-within:border-cyan-300/60">
          <Search size={15} className="text-slate-400" />
          <input
            aria-label="Search files"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search path or language"
            className="min-w-0 w-full bg-transparent text-sm text-slate-200 outline-none placeholder:text-slate-400 sm:w-56"
          />
        </div>
      </div>
      {files.length === 0 ? (
        <div className="rounded-xl border border-dashed border-line p-8 text-center text-sm text-slate-400">
          No file metrics were returned.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-line">
          <table className="w-full min-w-[760px] border-collapse text-left">
            <thead className="bg-ink/70">
              <tr className="border-b border-line">
                <th className="px-4 py-3">
                  <SortButton label="File" value="path" active={sortKey === "path"} ascending={ascending} onSort={changeSort} />
                </th>
                <th className="px-4 py-3">
                  <SortButton label="Language" value="language" active={sortKey === "language"} ascending={ascending} onSort={changeSort} />
                </th>
                <th className="px-4 py-3">
                  <SortButton label="LOC" value="loc" active={sortKey === "loc"} ascending={ascending} onSort={changeSort} />
                </th>
                <th className="px-4 py-3">
                  <SortButton label="Functions" value="function_count" active={sortKey === "function_count"} ascending={ascending} onSort={changeSort} />
                </th>
                <th className="px-4 py-3">
                  <SortButton label="Avg complexity" value="avg_complexity" active={sortKey === "avg_complexity"} ascending={ascending} onSort={changeSort} />
                </th>
                <th className="px-4 py-3">
                  <SortButton label="Max complexity" value="max_complexity" active={sortKey === "max_complexity"} ascending={ascending} onSort={changeSort} />
                </th>
                <th className="px-4 py-3">
                  <SortButton label="Tests" value="has_tests_flag" active={sortKey === "has_tests_flag"} ascending={ascending} onSort={changeSort} />
                </th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((file) => (
                <tr key={file.id} className="border-b border-line/60 last:border-0 hover:bg-white/[0.02]">
                  <td
                    className="max-w-[340px] truncate px-4 py-3 font-mono text-xs text-slate-200"
                    title={file.path}
                  >
                    {file.path}
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-400">{file.language || "—"}</td>
                  <td className="px-4 py-3 font-mono text-xs text-slate-300">
                    {file.loc.toLocaleString()}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-slate-300">{file.function_count}</td>
                  <td className="px-4 py-3 font-mono text-xs text-slate-300">
                    {file.avg_complexity.toFixed(1)}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-slate-300">
                    {file.max_complexity.toFixed(1)}
                  </td>
                  <td className="px-4 py-3">
                    {file.has_tests_flag ? (
                      <ShieldCheck aria-label="Has tests" size={16} className="text-emerald-300" />
                    ) : (
                      <ShieldX aria-label="No tests detected" size={16} className="text-slate-400" />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {filtered.length === 0 && (
            <p className="p-8 text-center text-sm text-slate-400">No files match this search.</p>
          )}
        </div>
      )}
    </div>
  );
}
