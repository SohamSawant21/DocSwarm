"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";
import { TopAppBar } from "@/components/TopAppBar";
import { SideNav } from "@/components/SideNav";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { RequireAuth } from "@/components/RequireAuth";
import { useAuthStore } from "@/store/useAuthStore";
import { useStore } from "@/store/useStore";
import type { BottleneckItem } from "@/types";

type BottleneckSortKey =
  | "bottleneck_score"
  | "fan_in"
  | "fan_out"
  | "instability"
  | "betweenness_centrality";

function getGradeBadgeClasses(grade: string): string {
  switch (grade) {
    case "A":
      return "bg-emerald-50 text-emerald-800 border-emerald-200";
    case "B":
      return "bg-blue-50 text-blue-800 border-blue-200";
    case "C":
      return "bg-amber-50 text-amber-800 border-amber-200";
    default:
      return "bg-red-50 text-red-800 border-red-200";
  }
}

function getSeverityBadgeClasses(severity: string): string {
  switch (severity.toLowerCase()) {
    case "critical":
      return "bg-error-container text-on-error-container border-error/20";
    case "high":
      return "bg-[#ffedd5] text-[#9a3412] border-[#fb923c]/30";
    case "medium":
      return "bg-[#fef3c7] text-[#92400e] border-[#f59e0b]/30";
    default:
      return "bg-surface-container text-on-surface-variant border-outline-variant";
  }
}

function formatDurationMs(ms: number): string {
  if (ms >= 1000) {
    return `${(ms / 1000).toFixed(2)}s`;
  }
  return `${ms}ms`;
}

function formatStageLabel(stage: string): string {
  return stage
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

const INSIGHTS_CONFIG_BASENAMES = new Set([
  "requirements.txt",
  "go.mod",
  "pom.xml",
  "build.gradle",
  "build.gradle.kts",
  "cmakelists.txt",
  "makefile",
  "dockerfile",
]);

const INSIGHTS_EXT_LANGUAGE_MAP: Record<string, string> = {
  py: "python",
  js: "javascript",
  jsx: "javascript",
  mjs: "javascript",
  cjs: "javascript",
  ts: "typescript",
  tsx: "typescript",
  java: "java",
  c: "c",
  h: "c",
  cpp: "cpp",
  cc: "cpp",
  cxx: "cpp",
  hpp: "cpp",
  hh: "cpp",
  hxx: "cpp",
  go: "go",
  md: "markdown",
  txt: "text",
  json: "json",
  yaml: "yaml",
  yml: "yaml",
  toml: "toml",
  xml: "xml",
};

const LANGUAGE_META: Record<string, { label: string; color: string }> = {
  python: { label: "Python", color: "#3b82f6" },
  typescript: { label: "TypeScript", color: "#4f46e5" },
  javascript: { label: "JavaScript", color: "#d97706" },
  java: { label: "Java", color: "#c2410c" },
  c: { label: "C", color: "#64748b" },
  cpp: { label: "C++", color: "#0d9488" },
  go: { label: "Go", color: "#0891b2" },
  json: { label: "JSON", color: "#78716c" },
  yaml: { label: "YAML", color: "#8b5cf6" },
  toml: { label: "TOML", color: "#78716c" },
  xml: { label: "XML", color: "#78716c" },
  markdown: { label: "Markdown", color: "#9ca3af" },
  config: { label: "Config", color: "#78716c" },
  text: { label: "Text", color: "#a1a1aa" },
  other: { label: "Other", color: "#a1a1aa" },
};

function inferInsightsLanguage(filePath: string, fileLanguage?: string): string {
  if (fileLanguage) {
    const norm = fileLanguage.toLowerCase();
    return norm === "tsx" ? "typescript" : norm;
  }
  const baseName = filePath.split("/").pop()?.toLowerCase() ?? "";
  if (INSIGHTS_CONFIG_BASENAMES.has(baseName)) return "config";
  const ext = baseName.includes(".") ? baseName.split(".").pop() ?? "" : "";
  return INSIGHTS_EXT_LANGUAGE_MAP[ext] ?? "other";
}

function getLanguageDisplay(key: string): { label: string; color: string } {
  const norm = key.toLowerCase();
  if (LANGUAGE_META[norm]) return LANGUAGE_META[norm];
  return { label: key.charAt(0).toUpperCase() + key.slice(1), color: "#94a3b8" };
}

function InsightsContent() {
  const router = useRouter();
  const user = useAuthStore((s) => s.user);
  const isHydrated = useAuthStore((s) => s.isHydrated);
  const {
    graphData,
    activeProjectName,
    intelligence,
    telemetry,
    isIntelligenceLoading,
    isRestoring,
    restoreSession,
    fetchProjectIntelligence,
    reset,
  } = useStore();

  const fetchedForRef = useRef<string | null>(null);
  const [sortKey, setSortKey] = useState<BottleneckSortKey>("bottleneck_score");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [orphansExpanded, setOrphansExpanded] = useState(false);

  useEffect(() => {
    if (!isHydrated || !user) return;
    if (!graphData && !isRestoring) {
      void restoreSession().then((ok) => {
        if (!ok) {
          toast.error("No active project found. Please open or upload a repository.");
          router.replace("/projects");
        }
      });
    }
  }, [isHydrated, user, graphData, isRestoring, restoreSession, router]);

  useEffect(() => {
    if (!isHydrated || !user || !graphData?.session_id) return;
    if (intelligence !== null) {
      fetchedForRef.current = graphData.session_id;
      return;
    }
    if (!isIntelligenceLoading && fetchedForRef.current !== graphData.session_id) {
      fetchedForRef.current = graphData.session_id;
      void fetchProjectIntelligence(graphData.session_id);
    }
  }, [
    isHydrated,
    user,
    graphData?.session_id,
    intelligence,
    isIntelligenceLoading,
    fetchProjectIntelligence,
  ]);

  const sortedBottlenecks = useMemo<BottleneckItem[]>(() => {
    const items = intelligence?.bottlenecks ?? [];
    return [...items].sort((a, b) => {
      const diff = a[sortKey] - b[sortKey];
      if (diff !== 0) {
        return sortDir === "desc" ? -diff : diff;
      }
      return a.file_path.localeCompare(b.file_path);
    });
  }, [intelligence?.bottlenecks, sortKey, sortDir]);

  const languageBreakdown = useMemo(() => {
    const counts: Record<string, number> = {};
    const telemetryMap = telemetry?.language_breakdown;

    if (telemetryMap && Object.keys(telemetryMap).length > 0) {
      for (const [lang, count] of Object.entries(telemetryMap)) {
        if (count > 0) {
          const norm = lang.toLowerCase() === "tsx" ? "typescript" : lang.toLowerCase();
          counts[norm] = (counts[norm] ?? 0) + count;
        }
      }
    } else if (graphData?.files) {
      for (const [filePath, meta] of Object.entries(graphData.files)) {
        const lang = inferInsightsLanguage(filePath, meta?.language);
        counts[lang] = (counts[lang] ?? 0) + 1;
      }
    }

    const total = Object.values(counts).reduce((acc, n) => acc + n, 0);
    const items = Object.entries(counts)
      .sort((a, b) => (b[1] !== a[1] ? b[1] - a[1] : a[0].localeCompare(b[0])))
      .map(([key, count]) => {
        const meta = getLanguageDisplay(key);
        const pct = total > 0 ? Math.round((count / total) * 100) : 0;
        return {
          key,
          label: meta.label,
          color: meta.color,
          count,
          pct,
          exactPct: total > 0 ? (count / total) * 100 : 0,
        };
      });

    return { total, items };
  }, [telemetry?.language_breakdown, graphData]);

  const handleSort = (key: BottleneckSortKey) => {
    if (sortKey === key) {
      setSortDir((prev) => (prev === "desc" ? "asc" : "desc"));
    } else {
      setSortKey(key);
      setSortDir("desc");
    }
  };

  const handleReset = () => {
    reset();
    router.replace("/");
  };

  if (isRestoring || !graphData || (isIntelligenceLoading && !intelligence)) {
    return (
      <>
        <TopAppBar onReset={handleReset} />
        <div className="flex-1 flex overflow-hidden relative pt-14">
          <SideNav />
          <main className="flex-1 ml-16 overflow-y-auto bg-surface-container p-8">
            <div className="max-w-6xl mx-auto space-y-6 animate-pulse">
              <div className="h-10 w-64 bg-surface-variant rounded-lg" />
              <div className="h-44 bg-surface rounded-xl border border-outline-variant" />
              <div className="h-52 bg-surface rounded-xl border border-outline-variant" />
              <div className="h-60 bg-surface rounded-xl border border-outline-variant" />
            </div>
          </main>
        </div>
      </>
    );
  }

  return (
    <>
      <TopAppBar onReset={handleReset} />
      <div className="flex-1 flex overflow-hidden relative pt-14">
        <SideNav />
        <main className="flex-1 ml-16 overflow-y-auto bg-surface-container p-8">
          <ErrorBoundary sectionName="Architecture Insights" onReset={handleReset}>
            <div className="max-w-6xl mx-auto pb-20 space-y-8">
              {/* 1. Header Row */}
              <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
                <div>
                  <h1 className="text-3xl font-display font-bold text-on-surface">
                    Architecture Insights
                  </h1>
                  <p className="text-on-surface-variant mt-1">
                    {activeProjectName || "Active Repository"} · Deterministic graph analytics &amp;
                    pipeline telemetry
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  <Link
                    href="/dashboard"
                    className="inline-flex items-center gap-2 px-4 py-2 rounded-md bg-primary text-on-primary text-ui-label font-ui-label hover:bg-on-primary-fixed-variant transition-colors"
                  >
                    <span className="material-symbols-outlined text-[1rem]">account_tree</span>
                    Open Graph
                  </Link>
                  <Link
                    href="/audit"
                    className="inline-flex items-center gap-2 px-4 py-2 rounded-md bg-surface-bright border border-outline-variant text-on-surface text-ui-label font-ui-label hover:bg-surface-variant transition-colors"
                  >
                    <span className="material-symbols-outlined text-[1rem]">security</span>
                    Security Audit
                  </Link>
                </div>
              </div>

              {!intelligence ? (
                <div className="bg-surface p-8 rounded-xl border border-outline-variant text-center">
                  <p className="text-on-surface-variant">
                    Architecture intelligence is currently unavailable for this project.
                  </p>
                </div>
              ) : (
                <>
                  {/* 2. Health Score Overview Card */}
                  <section className="bg-surface p-6 rounded-xl border border-outline-variant shadow-sm grid grid-cols-1 lg:grid-cols-12 gap-6">
                    <div className="lg:col-span-5 flex flex-col justify-between border-b lg:border-b-0 lg:border-r border-surface-variant pb-6 lg:pb-0 lg:pr-6">
                      <div>
                        <span className="text-xs font-semibold uppercase tracking-wider text-outline">
                          Deterministic Health Score
                        </span>
                        <div className="mt-3 flex items-center gap-4">
                          <div className="text-5xl font-bold text-on-surface tracking-tight">
                            {intelligence.health.score}
                            <span className="text-xl font-normal text-on-surface-variant">
                              {" "}
                              / 100
                            </span>
                          </div>
                          <span
                            className={`px-3.5 py-1.5 rounded-lg text-lg font-bold border ${getGradeBadgeClasses(
                              intelligence.health.grade
                            )}`}
                          >
                            Grade {intelligence.health.grade}
                          </span>
                        </div>
                      </div>

                      <div className="mt-6 grid grid-cols-2 gap-3">
                        <div className="p-3 rounded-lg bg-surface-container-low border border-surface-variant">
                          <div className="text-[0.68rem] uppercase tracking-wider text-outline">
                            Total Files
                          </div>
                          <div className="text-lg font-semibold text-on-surface mt-0.5">
                            {intelligence.total_nodes}
                          </div>
                        </div>
                        <div className="p-3 rounded-lg bg-surface-container-low border border-surface-variant">
                          <div className="text-[0.68rem] uppercase tracking-wider text-outline">
                            Resolved Edges
                          </div>
                          <div className="text-lg font-semibold text-on-surface mt-0.5">
                            {intelligence.total_edges}
                          </div>
                        </div>
                        <div className="p-3 rounded-lg bg-surface-container-low border border-surface-variant">
                          <div className="text-[0.68rem] uppercase tracking-wider text-outline">
                            Cyclic SCCs
                          </div>
                          <div className="text-lg font-semibold text-on-surface mt-0.5">
                            {intelligence.cycles.scc_count}
                          </div>
                        </div>
                        <div className="p-3 rounded-lg bg-surface-container-low border border-surface-variant">
                          <div className="text-[0.68rem] uppercase tracking-wider text-outline">
                            Exposed Entry Pts
                          </div>
                          <div className="text-lg font-semibold text-on-surface mt-0.5">
                            {intelligence.vulnerability_propagation.exposed_entry_points}
                          </div>
                        </div>
                      </div>
                    </div>

                    <div className="lg:col-span-7 space-y-4">
                      <span className="text-xs font-semibold uppercase tracking-wider text-outline block">
                        Penalty Breakdown
                      </span>
                      <div className="space-y-3.5">
                        {intelligence.health.breakdown.map((item) => {
                          const pct =
                            item.max_score > 0
                              ? Math.round((item.score / item.max_score) * 100)
                              : 100;
                          return (
                            <div key={item.category} className="space-y-1.5">
                              <div className="flex items-center justify-between gap-3 text-sm">
                                <span className="font-medium text-on-surface">
                                  {item.category}
                                </span>
                                <div className="flex items-center gap-2 shrink-0">
                                  <span className="text-xs text-on-surface-variant">
                                    {item.score} / {item.max_score}
                                  </span>
                                  <span
                                    className={`px-2 py-0.5 rounded text-xs font-semibold ${
                                      item.penalty > 0
                                        ? "bg-[#fef2f2] text-[#991b1b] border border-[#ef4444]/30"
                                        : "bg-emerald-50 text-emerald-800 border border-emerald-200"
                                    }`}
                                  >
                                    -{item.penalty}
                                  </span>
                                </div>
                              </div>
                              <div className="h-2 rounded-full bg-surface-variant overflow-hidden">
                                <div
                                  className={`h-full rounded-full transition-all ${
                                    item.penalty === 0
                                      ? "bg-emerald-500"
                                      : pct >= 60
                                      ? "bg-amber-500"
                                      : "bg-[#ba1a1a]"
                                  }`}
                                  style={{ width: `${pct}%` }}
                                />
                              </div>
                              <p className="text-xs text-on-surface-variant">{item.reason}</p>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  </section>

                  {/* 2b. Codebase Languages Card */}
                  <section className="bg-surface p-6 rounded-xl border border-outline-variant shadow-sm space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <h2 className="text-xl font-bold text-on-surface">Codebase Languages</h2>
                        <p className="text-sm text-on-surface-variant mt-0.5">
                          Multi-language file distribution across parsed repository modules.
                        </p>
                      </div>
                      {languageBreakdown.total > 0 && (
                        <span className="text-xs font-medium text-on-surface-variant">
                          {languageBreakdown.total} parsed file
                          {languageBreakdown.total === 1 ? "" : "s"}
                        </span>
                      )}
                    </div>

                    {languageBreakdown.total === 0 ? (
                      <p className="text-sm text-on-surface-variant">
                        No parsed source files available for language breakdown.
                      </p>
                    ) : (
                      <>
                        <div className="h-2.5 rounded-full overflow-hidden flex bg-surface-variant">
                          {languageBreakdown.items.map((item) => (
                            <div
                              key={item.key}
                              style={{
                                width: `${item.exactPct}%`,
                                backgroundColor: item.color,
                              }}
                              title={`${item.label}: ${item.count} (${item.pct}%)`}
                            />
                          ))}
                        </div>

                        <div className="flex flex-wrap gap-2">
                          {languageBreakdown.items.map((item) => (
                            <div
                              key={item.key}
                              className="inline-flex items-center gap-2 px-2.5 py-1 rounded-md bg-surface-container-low border border-surface-variant text-xs"
                            >
                              <span
                                className="w-2.5 h-2.5 rounded-full shrink-0"
                                style={{ backgroundColor: item.color }}
                              />
                              <span className="font-medium text-on-surface">{item.label}</span>
                              <span className="font-code text-on-surface-variant">
                                {item.count} ({item.pct}%)
                              </span>
                            </div>
                          ))}
                        </div>
                      </>
                    )}
                  </section>

                  {/* 3. Circular Dependencies Panel */}
                  <section className="bg-surface p-6 rounded-xl border border-outline-variant shadow-sm space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <h2 className="text-xl font-bold text-on-surface">
                          Circular Dependencies
                        </h2>
                        <p className="text-sm text-on-surface-variant mt-0.5">
                          {intelligence.cycles.scc_count} strongly connected component(s) involving{" "}
                          {intelligence.cycles.total_cyclic_nodes} cyclic file(s).
                        </p>
                      </div>
                      {intelligence.cycles.cycles_truncated && (
                        <span className="px-2.5 py-1 rounded-md bg-amber-50 text-amber-800 border border-amber-200 text-xs font-medium">
                          Showing bounded sample of cycles in dense SCCs
                        </span>
                      )}
                    </div>

                    {intelligence.cycles.scc_count === 0 ? (
                      <div className="flex items-center gap-2.5 p-4 rounded-lg bg-emerald-50 text-emerald-800 border border-emerald-200 text-sm">
                        <span className="material-symbols-outlined text-[1.15rem]">
                          check_circle
                        </span>
                        <span>No circular dependencies detected.</span>
                      </div>
                    ) : (
                      <div className="space-y-2.5">
                        {intelligence.cycles.cycles.map((cycle, idx) => (
                          <div
                            key={cycle.id}
                            className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3.5 rounded-lg bg-surface-container-low border border-surface-variant"
                          >
                            <div className="min-w-0 space-y-1">
                              <div className="flex items-center gap-2">
                                <span className="text-xs font-semibold text-on-surface">
                                  Cycle {idx + 1}
                                </span>
                                <span className="px-2 py-0.5 rounded bg-[#fee2e2] text-[#991b1b] text-[0.7rem] font-semibold">
                                  {cycle.length} files
                                </span>
                              </div>
                              <div className="font-code text-xs text-on-surface-variant break-all">
                                {[...cycle.nodes, cycle.nodes[0]].join(" → ")}
                              </div>
                            </div>
                            <Link
                              href={`/dashboard?mode=cycles&cycle=${encodeURIComponent(cycle.id)}`}
                              className="shrink-0 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-surface-bright border border-outline-variant text-xs font-medium text-on-surface hover:border-primary hover:text-primary transition-colors"
                            >
                              <span className="material-symbols-outlined text-[0.95rem]">
                                cycle
                              </span>
                              View on Graph
                            </Link>
                          </div>
                        ))}
                      </div>
                    )}
                  </section>

                  {/* 4. Bottlenecks & God Files Table */}
                  <section className="bg-surface p-6 rounded-xl border border-outline-variant shadow-sm space-y-4">
                    <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-2">
                      <div>
                        <h2 className="text-xl font-bold text-on-surface">
                          Bottlenecks &amp; God Files
                        </h2>
                        <p className="text-xs text-on-surface-variant mt-1">
                          Instability (<span className="font-code">I = fan_out / (fan_in + fan_out)</span>):
                          <span className="font-medium text-on-surface"> 0.00</span> = heavily
                          depended upon / hard to change safely;
                          <span className="font-medium text-on-surface"> 1.00</span> = consumer /
                          leaf module.
                        </p>
                      </div>
                    </div>

                    {sortedBottlenecks.length === 0 ? (
                      <div className="p-4 rounded-lg bg-surface-container-low border border-surface-variant text-sm text-on-surface-variant">
                        No multi-dependent bottleneck files detected in the dependency graph.
                      </div>
                    ) : (
                      <div className="overflow-x-auto border border-surface-variant rounded-lg">
                        <table className="w-full text-left border-collapse text-sm">
                          <thead className="bg-surface-container-low text-xs uppercase tracking-wider text-outline border-b border-surface-variant">
                            <tr>
                              <th className="py-3 px-4 font-semibold">File</th>
                              {(
                                [
                                  { key: "bottleneck_score", label: "Score" },
                                  { key: "fan_in", label: "Fan-In" },
                                  { key: "fan_out", label: "Fan-Out" },
                                  { key: "instability", label: "Instability" },
                                  { key: "betweenness_centrality", label: "Centrality" },
                                ] as { key: BottleneckSortKey; label: string }[]
                              ).map((col) => (
                                <th key={col.key} className="py-3 px-3 font-semibold">
                                  <button
                                    type="button"
                                    onClick={() => handleSort(col.key)}
                                    className="inline-flex items-center gap-1 hover:text-on-surface transition-colors"
                                  >
                                    <span>{col.label}</span>
                                    {sortKey === col.key && (
                                      <span className="material-symbols-outlined text-[0.9rem] text-primary">
                                        {sortDir === "desc" ? "arrow_downward" : "arrow_upward"}
                                      </span>
                                    )}
                                  </button>
                                </th>
                              ))}
                              <th className="py-3 px-4 font-semibold text-right">Action</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-surface-variant">
                            {sortedBottlenecks.map((item) => (
                              <tr
                                key={item.file_path}
                                className="hover:bg-surface-container-low/60 transition-colors"
                              >
                                <td className="py-3 px-4 max-w-xs">
                                  <div
                                    className="font-code text-xs font-medium text-on-surface truncate"
                                    title={item.file_path}
                                  >
                                    {item.file_path}
                                  </div>
                                  <div className="text-[0.7rem] text-on-surface-variant">
                                    {item.role}
                                  </div>
                                </td>
                                <td className="py-3 px-3 font-code text-xs text-on-surface font-semibold">
                                  {item.bottleneck_score.toFixed(2)}
                                </td>
                                <td className="py-3 px-3 font-code text-xs text-on-surface">
                                  {item.fan_in}
                                </td>
                                <td className="py-3 px-3 font-code text-xs text-on-surface">
                                  {item.fan_out}
                                </td>
                                <td className="py-3 px-3 font-code text-xs text-on-surface">
                                  {item.instability.toFixed(2)}
                                </td>
                                <td className="py-3 px-3 font-code text-xs text-on-surface">
                                  {item.betweenness_centrality.toFixed(4)}
                                </td>
                                <td className="py-3 px-4 text-right">
                                  <Link
                                    href={`/dashboard?mode=blast_radius&target=${encodeURIComponent(
                                      item.file_path
                                    )}`}
                                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-primary-fixed/70 text-on-primary-fixed text-xs font-medium hover:bg-primary-fixed transition-colors"
                                  >
                                    <span className="material-symbols-outlined text-[0.9rem]">
                                      radar
                                    </span>
                                    Simulate Impact
                                  </Link>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </section>

                  {/* 5. Security Vulnerability Propagation Panel */}
                  <section className="bg-surface p-6 rounded-xl border border-outline-variant shadow-sm space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <h2 className="text-xl font-bold text-on-surface">
                          Security Vulnerability Propagation
                        </h2>
                        <p className="text-sm text-on-surface-variant mt-0.5">
                          Upstream dependents and entry points reachable from audited findings.
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <span className="px-2.5 py-1 rounded-md bg-[#ffdad6]/60 text-[#93000a] font-medium">
                          {intelligence.vulnerability_propagation.direct_vulnerable_files} Direct
                          Vulnerable
                        </span>
                        <span className="px-2.5 py-1 rounded-md bg-[#fff7ed] text-[#9a3412] border border-[#fb923c]/30 font-medium">
                          {intelligence.vulnerability_propagation.transitively_exposed_files}{" "}
                          Transitively Exposed
                        </span>
                        <span className="px-2.5 py-1 rounded-md bg-surface-container text-on-surface font-medium">
                          {intelligence.vulnerability_propagation.exposed_entry_points} Exposed
                          Entry Pts/Routes
                        </span>
                      </div>
                    </div>

                    {intelligence.vulnerability_propagation.direct_vulnerable_files === 0 ? (
                      <div className="flex items-center gap-2.5 p-4 rounded-lg bg-emerald-50 text-emerald-800 border border-emerald-200 text-sm">
                        <span className="material-symbols-outlined text-[1.15rem]">
                          verified_user
                        </span>
                        <span>No security vulnerabilities or upstream exposures detected.</span>
                      </div>
                    ) : (
                      <div className="space-y-3">
                        {intelligence.vulnerability_propagation.chains.map((chain) => (
                          <div
                            key={chain.vulnerable_file}
                            className="p-4 rounded-lg bg-surface-container-low border border-surface-variant space-y-2.5"
                          >
                            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                              <div className="flex items-center gap-2.5 min-w-0">
                                <span
                                  className={`shrink-0 px-2 py-0.5 rounded text-xs font-semibold border ${getSeverityBadgeClasses(
                                    chain.highest_severity
                                  )}`}
                                >
                                  {chain.highest_severity}
                                </span>
                                <span
                                  className="font-code text-sm font-semibold text-on-surface truncate"
                                  title={chain.vulnerable_file}
                                >
                                  {chain.vulnerable_file}
                                </span>
                                <span className="text-xs text-on-surface-variant shrink-0">
                                  ({chain.finding_count} finding
                                  {chain.finding_count === 1 ? "" : "s"} ·{" "}
                                  {chain.exposed_files.length} exposed)
                                </span>
                              </div>
                              <div className="flex items-center gap-2 shrink-0">
                                <Link
                                  href={`/dashboard?mode=security&target=${encodeURIComponent(
                                    chain.vulnerable_file
                                  )}`}
                                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-surface-bright border border-outline-variant text-xs font-medium text-on-surface hover:border-primary hover:text-primary transition-colors"
                                >
                                  <span className="material-symbols-outlined text-[0.9rem]">
                                    shield
                                  </span>
                                  Inspect on Graph
                                </Link>
                                <Link
                                  href="/audit"
                                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-surface-bright border border-outline-variant text-xs font-medium text-on-surface hover:bg-surface-variant transition-colors"
                                >
                                  View Audit
                                </Link>
                              </div>
                            </div>

                            {chain.sample_chains.length > 0 && (
                              <div className="space-y-1 pl-1">
                                {chain.sample_chains.map((pathList, idx) => (
                                  <div
                                    key={`${chain.vulnerable_file}-p-${idx}`}
                                    className="font-code text-xs text-on-surface-variant break-all"
                                  >
                                    {pathList.join(" → ")}
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </section>

                  {/* 6. Orphan / Dead-Code Candidates (Collapsible Section) */}
                  <section className="bg-surface p-6 rounded-xl border border-outline-variant shadow-sm space-y-3">
                    <button
                      type="button"
                      onClick={() => setOrphansExpanded((prev) => !prev)}
                      className="w-full flex items-center justify-between gap-3 text-left"
                    >
                      <div>
                        <h2 className="text-xl font-bold text-on-surface">
                          Orphan Candidates ({intelligence.orphans.length})
                        </h2>
                        <p className="text-xs text-on-surface-variant mt-0.5">
                          Static import analysis only—verify dynamic imports, reflection, CLI
                          scripts, or framework hooks before removing files.
                        </p>
                      </div>
                      <span className="material-symbols-outlined text-on-surface-variant">
                        {orphansExpanded ? "expand_less" : "expand_more"}
                      </span>
                    </button>

                    {orphansExpanded && (
                      <div className="pt-3 border-t border-surface-variant space-y-2">
                        {intelligence.orphans.length === 0 ? (
                          <p className="text-sm text-on-surface-variant">
                            No orphan code candidates detected.
                          </p>
                        ) : (
                          intelligence.orphans.map((item) => (
                            <div
                              key={item.file_path}
                              className="flex items-center justify-between gap-3 px-3 py-2 rounded-lg bg-surface-container-low border border-surface-variant"
                            >
                              <div className="min-w-0">
                                <div
                                  className="font-code text-xs font-medium text-on-surface truncate"
                                  title={item.file_path}
                                >
                                  {item.file_path}
                                </div>
                                <div className="text-[0.7rem] text-on-surface-variant">
                                  {item.role} · fan_out={item.fan_out}
                                </div>
                              </div>
                              <Link
                                href={`/dashboard?mode=blast_radius&target=${encodeURIComponent(
                                  item.file_path
                                )}`}
                                className="shrink-0 px-2.5 py-1 rounded-md bg-surface-bright border border-outline-variant text-xs font-medium text-on-surface hover:border-primary hover:text-primary transition-colors"
                              >
                                Inspect
                              </Link>
                            </div>
                          ))
                        )}
                      </div>
                    )}
                  </section>

                  {/* 7. Pipeline Efficiency & Telemetry Card */}
                  <section className="bg-surface p-6 rounded-xl border border-outline-variant shadow-sm space-y-4">
                    <div>
                      <h2 className="text-xl font-bold text-on-surface">
                        Pipeline Efficiency &amp; Telemetry
                      </h2>
                      <p className="text-sm text-on-surface-variant mt-0.5">
                        Static triage filtering, SQLite audit cache savings, and stage timings.
                      </p>
                    </div>

                    {!telemetry ? (
                      <div className="p-4 rounded-lg bg-surface-container-low border border-surface-variant text-sm text-on-surface-variant flex items-start gap-2.5">
                        <span className="material-symbols-outlined text-[1.15rem] text-primary mt-0.5">
                          info
                        </span>
                        <span>
                          Pipeline timing and cache telemetry are recorded for newly ingested
                          repositories; the graph intelligence metrics above were computed
                          retroactively from stored project artifacts.
                        </span>
                      </div>
                    ) : (
                      <>
                        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">
                          <div className="p-3 rounded-lg bg-surface-container-low border border-surface-variant">
                            <div className="text-[0.65rem] uppercase tracking-wider text-outline">
                              Files Parsed
                            </div>
                            <div className="text-lg font-semibold text-on-surface mt-0.5">
                              {telemetry.total_files_parsed}
                            </div>
                          </div>
                          <div className="p-3 rounded-lg bg-surface-container-low border border-surface-variant">
                            <div className="text-[0.65rem] uppercase tracking-wider text-outline">
                              Edges Resolved
                            </div>
                            <div className="text-lg font-semibold text-on-surface mt-0.5">
                              {telemetry.total_edges_resolved}
                            </div>
                          </div>
                          <div className="p-3 rounded-lg bg-surface-container-low border border-surface-variant">
                            <div className="text-[0.65rem] uppercase tracking-wider text-outline">
                              Triage Skipped
                            </div>
                            <div className="text-lg font-semibold text-on-surface mt-0.5">
                              {telemetry.static_triage_skipped}
                              <span className="text-xs font-normal text-on-surface-variant ml-1">
                                (
                                {Math.round(
                                  (telemetry.static_triage_skipped /
                                    Math.max(1, telemetry.total_files_parsed)) *
                                    100
                                )}
                                %)
                              </span>
                            </div>
                          </div>
                          <div className="p-3 rounded-lg bg-surface-container-low border border-surface-variant">
                            <div className="text-[0.65rem] uppercase tracking-wider text-outline">
                              Cache Hits
                            </div>
                            <div className="text-lg font-semibold text-on-surface mt-0.5">
                              {telemetry.audit_cache_hits}
                            </div>
                          </div>
                          <div className="p-3 rounded-lg bg-surface-container-low border border-surface-variant">
                            <div className="text-[0.65rem] uppercase tracking-wider text-outline">
                              Calls Avoided
                            </div>
                            <div className="text-lg font-semibold text-primary mt-0.5">
                              {telemetry.audit_llm_calls_avoided}
                            </div>
                          </div>
                          <div className="p-3 rounded-lg bg-surface-container-low border border-surface-variant">
                            <div className="text-[0.65rem] uppercase tracking-wider text-outline">
                              LLM Files / Batches
                            </div>
                            <div className="text-lg font-semibold text-on-surface mt-0.5">
                              {telemetry.audit_llm_files_analyzed} / {telemetry.audit_llm_batches}
                            </div>
                          </div>
                          <div className="p-3 rounded-lg bg-surface-container-low border border-surface-variant">
                            <div className="text-[0.65rem] uppercase tracking-wider text-outline">
                              Total Duration
                            </div>
                            <div className="text-lg font-semibold text-on-surface mt-0.5">
                              {formatDurationMs(telemetry.duration_ms)}
                            </div>
                          </div>
                        </div>

                        {Object.keys(telemetry.stage_durations_ms).length > 0 && (
                          <div className="pt-2 space-y-2">
                            <div className="text-xs font-semibold uppercase tracking-wider text-outline">
                              Stage Durations
                            </div>
                            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
                              {Object.entries(telemetry.stage_durations_ms).map(([stage, ms]) => {
                                const share =
                                  telemetry.duration_ms > 0
                                    ? Math.min(100, Math.round((ms / telemetry.duration_ms) * 100))
                                    : 0;
                                return (
                                  <div
                                    key={stage}
                                    className="p-2.5 rounded-lg bg-surface-container-low border border-surface-variant space-y-1.5"
                                  >
                                    <div className="flex items-center justify-between text-xs">
                                      <span className="font-medium text-on-surface">
                                        {formatStageLabel(stage)}
                                      </span>
                                      <span className="font-code text-on-surface-variant">
                                        {formatDurationMs(ms)}
                                      </span>
                                    </div>
                                    <div className="h-1.5 rounded-full bg-surface-variant overflow-hidden">
                                      <div
                                        className="h-full rounded-full bg-primary"
                                        style={{ width: `${share}%` }}
                                      />
                                    </div>
                                  </div>
                                );
                              })}
                            </div>
                          </div>
                        )}
                      </>
                    )}
                  </section>
                </>
              )}
            </div>
          </ErrorBoundary>
        </main>
      </div>
    </>
  );
}

export default function InsightsPage() {
  return (
    <RequireAuth>
      <InsightsContent />
    </RequireAuth>
  );
}
