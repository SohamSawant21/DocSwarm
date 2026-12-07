"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import toast from "react-hot-toast";
import { TopAppBar } from "@/components/TopAppBar";
import { SideNav } from "@/components/SideNav";
import { FileTree } from "@/components/FileTree";
import { GraphCanvas } from "@/components/GraphCanvas";
import { RightPanel } from "@/components/RightPanel";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { RequireAuth } from "@/components/RequireAuth";
import { useAuthStore } from "@/store/useAuthStore";
import { useStore } from "@/store/useStore";

function DashboardContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const user = useAuthStore((s) => s.user);
  const isHydrated = useAuthStore((s) => s.isHydrated);
  const {
    graphData,
    selectedNodeId,
    setSelectedNodeId,
    activeFileContent,
    isFileLoading,
    reset,
    uploadId,
    isRestoring,
    restoreSession,
    intelligence,
    isIntelligenceLoading,
    fetchProjectIntelligence,
    simulateBlastRadius,
    setGraphOverlayMode,
    setActiveCycleId,
  } = useStore();

  const fetchedIntelligenceForRef = useRef<string | null>(null);
  const appliedDeepLinkRef = useRef<string | null>(null);

  const [rightPanelWidth, setRightPanelWidth] = useState(400);
  const [isResizing, setIsResizing] = useState(false);

  useEffect(() => {
    if (!isResizing) return;

    const handleMouseMove = (e: MouseEvent) => {
      const newWidth = window.innerWidth - e.clientX;
      const maxWidth = Math.min(800, window.innerWidth - 300);
      if (newWidth >= 250 && newWidth <= maxWidth) {
        setRightPanelWidth(newWidth);
      }
    };

    const handleMouseUp = () => {
      setIsResizing(false);
    };

    document.addEventListener("mousemove", handleMouseMove);
    document.addEventListener("mouseup", handleMouseUp);
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";

    return () => {
      document.removeEventListener("mousemove", handleMouseMove);
      document.removeEventListener("mouseup", handleMouseUp);
      document.body.style.cursor = "default";
      document.body.style.userSelect = "auto";
    };
  }, [isResizing]);

  const handleMouseDown = (e: React.MouseEvent) => {
    e.preventDefault();
    setIsResizing(true);
  };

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
      fetchedIntelligenceForRef.current = graphData.session_id;
      return;
    }
    if (!isIntelligenceLoading && fetchedIntelligenceForRef.current !== graphData.session_id) {
      fetchedIntelligenceForRef.current = graphData.session_id;
      void fetchProjectIntelligence(graphData.session_id);
    }
  }, [isHydrated, user, graphData?.session_id, intelligence, isIntelligenceLoading, fetchProjectIntelligence]);

  useEffect(() => {
    if (!isHydrated || !user || !graphData?.session_id) return;

    const modeParam = searchParams.get("mode");
    if (!modeParam) return;

    const targetParam = searchParams.get("target");
    const cycleParam = searchParams.get("cycle");
    const rawQuery = searchParams.toString();
    const deepLinkKey = `${graphData.session_id}::${rawQuery}`;
    if (appliedDeepLinkRef.current === deepLinkKey) return;

    if (modeParam === "cycles" && cycleParam && !intelligence && isIntelligenceLoading) {
      return;
    }

    appliedDeepLinkRef.current = deepLinkKey;

    if (modeParam === "blast_radius" && targetParam) {
      setSelectedNodeId(targetParam);
      void simulateBlastRadius(graphData.session_id, targetParam);
    } else if (modeParam === "blast_radius") {
      setGraphOverlayMode("blast_radius");
    } else if (modeParam === "cycles") {
      setGraphOverlayMode("cycles");
      setActiveCycleId(cycleParam || null);
      if (cycleParam && intelligence) {
        const matched = intelligence.cycles.cycles.find((c) => c.id === cycleParam);
        if (matched?.nodes.length) {
          setSelectedNodeId(matched.nodes[0]);
        }
      }
    } else if (modeParam === "security") {
      setGraphOverlayMode("security");
      if (targetParam) {
        setSelectedNodeId(targetParam);
      }
    }

    router.replace("/dashboard", { scroll: false });
  }, [
    isHydrated,
    user,
    graphData?.session_id,
    searchParams,
    intelligence,
    isIntelligenceLoading,
    setSelectedNodeId,
    simulateBlastRadius,
    setGraphOverlayMode,
    setActiveCycleId,
    router,
  ]);

  const handleReset = () => {
    reset();
    router.replace("/");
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
        <main className="flex-1 ml-16 flex flex-col md:flex-row h-full overflow-hidden">
          <ErrorBoundary sectionName="Application Engine" onReset={handleReset}>
            <div className="flex-1 flex overflow-hidden animate-fade-in">
              <ErrorBoundary sectionName="File Explorer">
                <FileTree
                  data={graphData}
                  selectedNodeId={selectedNodeId}
                  onSelectNode={setSelectedNodeId}
                />
              </ErrorBoundary>
              <ErrorBoundary sectionName="Graph Canvas">
                <GraphCanvas
                  data={graphData}
                  selectedNodeId={selectedNodeId}
                  onSelectNode={setSelectedNodeId}
                  activeFileContent={activeFileContent}
                  isFileLoading={isFileLoading}
                />
              </ErrorBoundary>
            </div>

            <div
              onMouseDown={handleMouseDown}
              className="hidden md:block w-1 cursor-col-resize bg-surface-variant hover:bg-primary transition-colors flex-shrink-0 z-20"
              title="Drag to resize AI Chat panel"
            />
            <div
              style={{ "--panel-width": `${rightPanelWidth}px` } as React.CSSProperties}
              className="flex-shrink-0 h-full overflow-hidden flex flex-col border-l border-surface-variant bg-surface-bright w-full md:w-[var(--panel-width)]"
            >
              <ErrorBoundary sectionName="Intelligence Panel">
                <RightPanel
                  key={`${graphData.session_id}-${uploadId}`}
                  sessionId={graphData.session_id}
                  selectedNodeId={selectedNodeId}
                  selectedNodeData={selectedNodeId && graphData ? graphData.files[selectedNodeId] : null}
                  activeFileContent={activeFileContent}
                />
              </ErrorBoundary>
            </div>
          </ErrorBoundary>
        </main>
      </div>
    </>
  );
}

function DashboardFallback() {
  return (
    <div className="flex-1 flex flex-col items-center justify-center bg-surface h-screen">
      <span className="material-symbols-outlined animate-spin text-[3rem] text-primary mb-4">
        progress_activity
      </span>
      <h2 className="font-h2 text-h2 text-on-surface">Loading Workspace...</h2>
    </div>
  );
}

export default function Dashboard() {
  return (
    <RequireAuth>
      <Suspense fallback={<DashboardFallback />}>
        <DashboardContent />
      </Suspense>
    </RequireAuth>
  );
}
