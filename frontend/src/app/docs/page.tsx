"use client";

import { useEffect, useState, useRef, useCallback } from "react";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";
import { TopAppBar } from "@/components/TopAppBar";
import { SideNav } from "@/components/SideNav";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { RequireAuth } from "@/components/RequireAuth";
import { MarkdownViewer } from "@/components/MarkdownViewer";
import { apiFetch, endpoints } from "@/lib/api";
import { useAuthStore } from "@/store/useAuthStore";
import { useStore } from "@/store/useStore";

function DocsContent() {
  const router = useRouter();
  const user = useAuthStore((s) => s.user);
  const isHydrated = useAuthStore((s) => s.isHydrated);
  const {
    graphData,
    reset,
    isRestoring,
    restoreSession,
    cachedDocsMarkdown,
    setCachedDocsMarkdown,
  } = useStore();

  const [isGenerating, setIsGenerating] = useState<boolean>(false);
  const isGeneratingRef = useRef<boolean>(false);
  const initializedSessionRef = useRef<string | null>(null);

  const sessionId = graphData?.session_id ?? null;

  const generateDocs = useCallback(
    async (force: boolean = false) => {
      if (!sessionId) return;
      if (isGeneratingRef.current) return;

      setIsGenerating(true);
      isGeneratingRef.current = true;
      if (force) {
        setCachedDocsMarkdown(null);
      }

      try {
        const response = await apiFetch(endpoints.generateDocs, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ session_id: sessionId, force }),
        });

        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
          toast.error(data.detail || "Failed to generate documentation");
          return;
        }

        setCachedDocsMarkdown(data.docs);
        toast.success("Documentation generated successfully!");
      } catch (err: unknown) {
        toast.error("An error occurred while generating documentation.");
        console.error(err);
      } finally {
        setIsGenerating(false);
        isGeneratingRef.current = false;
      }
    },
    [sessionId, setCachedDocsMarkdown]
  );

  useEffect(() => {
    if (!isHydrated || !user) return;

    if (!graphData) {
      if (!isRestoring) {
        void restoreSession().then((ok) => {
          if (!ok) {
            toast.error("No active project found. Please open or upload a repository.");
            router.replace("/projects");
          }
        });
      }
      return;
    }

    if (sessionId && initializedSessionRef.current !== sessionId) {
      initializedSessionRef.current = sessionId;
      if (cachedDocsMarkdown === null) {
        void generateDocs(false);
      }
    }
  }, [
    isHydrated,
    user,
    graphData,
    sessionId,
    cachedDocsMarkdown,
    isRestoring,
    restoreSession,
    router,
    generateDocs,
  ]);

  const handleReset = () => {
    reset();
    router.replace("/");
  };

  const handleDownload = () => {
    if (!cachedDocsMarkdown) {
      toast.error("No documentation available to download.");
      return;
    }

    try {
      const blob = new Blob([cachedDocsMarkdown], { type: "text/markdown;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "README.md";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      toast.success("Downloaded README.md successfully!");
    } catch (err) {
      console.error("Failed to download documentation:", err);
      toast.error("Failed to download documentation.");
    }
  };

  if (isRestoring || !graphData) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center bg-surface h-screen">
        <span className="material-symbols-outlined animate-spin text-[3rem] text-primary mb-4">
          progress_activity
        </span>
        <h2 className="font-h2 text-h2 text-on-surface">Restoring Project...</h2>
      </div>
    );
  }

  return (
    <>
      <TopAppBar onReset={handleReset} />
      <div className="flex-1 flex overflow-hidden relative pt-14">
        <SideNav />
        <main className="flex-1 ml-16 flex flex-col h-full overflow-hidden bg-surface">
          <ErrorBoundary sectionName="AI Docs Engine" onReset={handleReset}>
            <div className="w-full max-w-5xl mx-auto p-8 h-full flex flex-col">
              <div className="flex justify-between items-center mb-8 shrink-0">
                <div>
                  <h1 className="text-3xl font-display font-bold text-on-surface">
                    Repository Documentation
                  </h1>
                  <p className="text-on-surface-variant mt-2">
                    AI-generated architecture and API reference
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  {cachedDocsMarkdown && (
                    <button
                      onClick={handleDownload}
                      className="bg-surface-container-high text-on-surface px-6 py-2.5 rounded-md font-ui-label text-ui-label transition-all duration-200 flex items-center gap-2 shadow-sm border border-outline-variant hover:scale-[1.02] active:scale-[0.98] hover:bg-surface-container-highest"
                    >
                      <span className="material-symbols-outlined text-[1.1250rem]">download</span>
                      Download README.md
                    </button>
                  )}
                  <button
                    onClick={() => void generateDocs(true)}
                    disabled={isGenerating}
                    className={`bg-primary text-on-primary px-6 py-2.5 rounded-md font-ui-label text-ui-label transition-all duration-200 flex items-center gap-2 shadow-sm ${
                      isGenerating
                        ? "opacity-70 cursor-not-allowed"
                        : "hover:scale-[1.02] active:scale-[0.98] hover:bg-on-primary-fixed-variant"
                    }`}
                  >
                    <span
                      className={`material-symbols-outlined text-[1.1250rem] ${
                        isGenerating ? "animate-spin" : ""
                      }`}
                    >
                      {isGenerating ? "progress_activity" : "auto_awesome"}
                    </span>
                    {isGenerating ? "Generating..." : cachedDocsMarkdown ? "Regenerate Docs" : "Generate Docs"}
                  </button>
                </div>
              </div>

              <div className="flex-1 overflow-y-auto bg-surface-bright rounded-xl border border-outline-variant shadow-sm p-8 markdown-body">
                {!cachedDocsMarkdown && !isGenerating && (
                  <div className="h-full flex flex-col items-center justify-center text-on-surface-variant opacity-70">
                    <span className="material-symbols-outlined text-[4rem] mb-4">description</span>
                    <p>Click &quot;Generate Docs&quot; to create documentation for your repository.</p>
                  </div>
                )}

                {isGenerating && !cachedDocsMarkdown && (
                  <div className="h-full flex flex-col items-center justify-center text-primary animate-pulse">
                    <span className="material-symbols-outlined text-[4rem] mb-4 animate-spin">
                      progress_activity
                    </span>
                    <p className="text-on-surface">
                      Analyzing repository and generating documentation...
                    </p>
                    <p className="text-on-surface-variant text-sm mt-2 text-center">
                      This may take a moment depending on the size of your project.
                    </p>
                  </div>
                )}

                {cachedDocsMarkdown && (
                  <div className="prose prose-slate max-w-none prose-headings:font-display prose-a:text-primary">
                    <MarkdownViewer content={cachedDocsMarkdown} />
                  </div>
                )}
              </div>
            </div>
          </ErrorBoundary>
        </main>
      </div>
    </>
  );
}

export default function DocsPage() {
  return (
    <RequireAuth>
      <DocsContent />
    </RequireAuth>
  );
}
