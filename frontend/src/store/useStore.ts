import { create } from "zustand";
import { persist } from "zustand/middleware";
import { apiFetch, endpoints } from "@/lib/api";
import type {
  BlastRadiusReport,
  FileAuditResult,
  GraphIntelligenceReport,
  GraphOverlayMode,
  HydratedProjectResponse,
  PipelineTelemetry,
  ProjectIntelligenceResponse,
  ProjectSummary,
  UploadResponse,
} from "@/types";

let intelligenceReqSeq = 0;
let blastRadiusReqSeq = 0;

interface AppState {
  graphData: UploadResponse | null;
  selectedNodeId: string | null;
  activeFileContent: string | null;
  isFileLoading: boolean;
  uploadId: number;
  currentTaskId: string | null;
  activeProjectId: string | null;
  activeProjectName: string | null;
  cachedDocsMarkdown: string | null;
  projects: ProjectSummary[];
  isProjectsLoading: boolean;
  isRestoring: boolean;

  intelligence: GraphIntelligenceReport | null;
  telemetry: PipelineTelemetry | null;
  isIntelligenceLoading: boolean;
  graphOverlayMode: GraphOverlayMode;
  activeCycleId: string | null;
  blastRadius: BlastRadiusReport | null;
  blastRadiusTarget: string | null;
  isBlastRadiusLoading: boolean;
  blastRadiusError: string | null;

  setGraphData: (data: UploadResponse | null, taskId?: string, projectName?: string | null) => void;
  setSelectedNodeId: (id: string | null) => void;
  setCachedDocsMarkdown: (docs: string | null) => void;
  reset: () => void;
  resetWorkspace: () => void;
  fetchFileContent: (sessionId: string, filepath: string) => Promise<void>;
  fetchProjects: () => Promise<ProjectSummary[]>;
  loadProject: (projectId: string) => Promise<boolean>;
  deleteProject: (projectId: string) => Promise<boolean>;
  incrementUploadId: () => void;
  restoreSession: () => Promise<boolean>;
  fetchProjectIntelligence: (projectId: string) => Promise<void>;
  simulateBlastRadius: (projectId: string, filepath: string) => Promise<void>;
  setGraphOverlayMode: (mode: GraphOverlayMode) => void;
  setActiveCycleId: (cycleId: string | null) => void;
  clearBlastRadius: () => void;
}

function normalizeAuditResults(
  raw: HydratedProjectResponse["audit_results"]
): Record<string, FileAuditResult> {
  if (!raw) return {};
  if (Array.isArray(raw)) {
    return Object.fromEntries(raw.map((item) => [item.file_path, item]));
  }
  return raw;
}

const INITIAL_OVERLAY_STATE = {
  intelligence: null as GraphIntelligenceReport | null,
  telemetry: null as PipelineTelemetry | null,
  isIntelligenceLoading: false,
  graphOverlayMode: "standard" as GraphOverlayMode,
  activeCycleId: null as string | null,
  blastRadius: null as BlastRadiusReport | null,
  blastRadiusTarget: null as string | null,
  isBlastRadiusLoading: false,
  blastRadiusError: null as string | null,
};

export const useStore = create<AppState>()(
  persist(
    (set, get) => ({
      graphData: null,
      selectedNodeId: null,
      activeFileContent: null,
      isFileLoading: false,
      uploadId: 0,
      currentTaskId: null,
      activeProjectId: null,
      activeProjectName: null,
      cachedDocsMarkdown: null,
      projects: [],
      isProjectsLoading: false,
      isRestoring: false,
      ...INITIAL_OVERLAY_STATE,

      setGraphData: (data, taskId, projectName) => {
        intelligenceReqSeq += 1;
        blastRadiusReqSeq += 1;
        set((state) => ({
          graphData: data,
          activeProjectId: data?.session_id ?? null,
          currentTaskId: taskId ?? state.currentTaskId,
          activeProjectName: projectName !== undefined ? projectName : state.activeProjectName,
          selectedNodeId: null,
          activeFileContent: null,
          cachedDocsMarkdown: null,
          uploadId: state.uploadId + 1,
          ...INITIAL_OVERLAY_STATE,
        }));
      },

      setSelectedNodeId: (id) => {
        set({ selectedNodeId: id });
        const { graphData, fetchFileContent } = get();
        if (id && graphData?.session_id) {
          fetchFileContent(graphData.session_id, id);
        } else {
          set({ activeFileContent: null, isFileLoading: false });
        }
      },

      setCachedDocsMarkdown: (docs) => set({ cachedDocsMarkdown: docs }),

      reset: () => {
        get().resetWorkspace();
      },

      resetWorkspace: () => {
        intelligenceReqSeq += 1;
        blastRadiusReqSeq += 1;
        set((state) => ({
          graphData: null,
          selectedNodeId: null,
          activeFileContent: null,
          isFileLoading: false,
          currentTaskId: null,
          activeProjectId: null,
          activeProjectName: null,
          cachedDocsMarkdown: null,
          projects: [],
          isProjectsLoading: false,
          isRestoring: false,
          uploadId: state.uploadId + 1,
          ...INITIAL_OVERLAY_STATE,
        }));
      },

      incrementUploadId: () => set((state) => ({ uploadId: state.uploadId + 1 })),

      fetchFileContent: async (sessionId: string, filepath: string) => {
        set({ isFileLoading: true, activeFileContent: null });
        try {
          const res = await apiFetch(endpoints.fileContent(sessionId, filepath));
          if (!res.ok) {
            const data = await res.json().catch(() => ({}));
            set({ activeFileContent: `Error: ${data.detail || "Unable to load file content"}` });
            return;
          }
          const data = await res.json();
          set({ activeFileContent: data.content });
        } catch (err: unknown) {
          if (err instanceof Error && err.name === "AbortError") return;
          set({ activeFileContent: "Error: Could not connect to backend to fetch file." });
        } finally {
          set({ isFileLoading: false });
        }
      },

      fetchProjects: async () => {
        set({ isProjectsLoading: true });
        try {
          const res = await apiFetch(endpoints.projects);
          if (!res.ok) {
            return [];
          }
          const data: ProjectSummary[] = await res.json();
          const sorted = [...data].sort(
            (a, b) => new Date(b.last_accessed).getTime() - new Date(a.last_accessed).getTime()
          );
          set({ projects: sorted });
          return sorted;
        } catch {
          return [];
        } finally {
          set({ isProjectsLoading: false });
        }
      },

      loadProject: async (projectId: string) => {
        intelligenceReqSeq += 1;
        blastRadiusReqSeq += 1;
        set({ isRestoring: true });
        try {
          const res = await apiFetch(endpoints.projectById(projectId));
          if (!res.ok) {
            set({
              activeProjectId: null,
              currentTaskId: null,
              activeProjectName: null,
              graphData: null,
              selectedNodeId: null,
              activeFileContent: null,
              cachedDocsMarkdown: null,
              ...INITIAL_OVERLAY_STATE,
            });
            return false;
          }

          const project: HydratedProjectResponse = await res.json();
          if (project.status !== "completed" || !project.graph || !project.files || !project.file_tree) {
            set({
              activeProjectId: null,
              currentTaskId: null,
              activeProjectName: null,
              graphData: null,
              ...INITIAL_OVERLAY_STATE,
            });
            return false;
          }

          const hydrated: UploadResponse = {
            message: project.message || "Project loaded",
            session_id: project.session_id || project.id,
            graph: project.graph,
            files: project.files,
            file_tree: project.file_tree,
            audit_results: normalizeAuditResults(project.audit_results),
          };

          set((state) => ({
            graphData: hydrated,
            activeProjectId: project.id,
            currentTaskId: project.task_id,
            activeProjectName: project.name,
            cachedDocsMarkdown: project.docs_markdown,
            selectedNodeId: null,
            activeFileContent: null,
            isFileLoading: false,
            uploadId: state.uploadId + 1,
            ...INITIAL_OVERLAY_STATE,
            intelligence: project.intelligence ?? null,
            telemetry: project.telemetry ?? null,
          }));
          return true;
        } catch {
          set({
            activeProjectId: null,
            currentTaskId: null,
            activeProjectName: null,
            graphData: null,
            selectedNodeId: null,
            activeFileContent: null,
            cachedDocsMarkdown: null,
            ...INITIAL_OVERLAY_STATE,
          });
          return false;
        } finally {
          set({ isRestoring: false });
        }
      },

      deleteProject: async (projectId: string) => {
        try {
          const res = await apiFetch(endpoints.projectById(projectId), {
            method: "DELETE",
          });
          if (!res.ok) return false;

          set((state) => {
            const remaining = state.projects.filter((p) => p.id !== projectId);
            if (state.activeProjectId === projectId) {
              intelligenceReqSeq += 1;
              blastRadiusReqSeq += 1;
              return {
                projects: remaining,
                graphData: null,
                selectedNodeId: null,
                activeFileContent: null,
                isFileLoading: false,
                currentTaskId: null,
                activeProjectId: null,
                activeProjectName: null,
                cachedDocsMarkdown: null,
                uploadId: state.uploadId + 1,
                ...INITIAL_OVERLAY_STATE,
              };
            }
            return { projects: remaining };
          });
          return true;
        } catch {
          return false;
        }
      },

      restoreSession: async () => {
        const { activeProjectId, currentTaskId, loadProject } = get();

        if (activeProjectId) {
          const loaded = await loadProject(activeProjectId);
          if (loaded) return true;
        }

        if (currentTaskId) {
          set({ isRestoring: true });
          try {
            const res = await apiFetch(endpoints.status(currentTaskId));
            if (!res.ok) throw new Error("Failed to get status");
            const statusData = await res.json();
            if (statusData.status === "completed" && statusData.result) {
              const result: UploadResponse = statusData.result;
              intelligenceReqSeq += 1;
              blastRadiusReqSeq += 1;
              set((state) => ({
                graphData: result,
                activeProjectId: result.session_id,
                selectedNodeId: null,
                activeFileContent: null,
                cachedDocsMarkdown: null,
                uploadId: state.uploadId + 1,
                ...INITIAL_OVERLAY_STATE,
              }));
              return true;
            }
          } catch {
            // Fall through to clean reset
          } finally {
            set({ isRestoring: false });
          }
        }

        intelligenceReqSeq += 1;
        blastRadiusReqSeq += 1;
        set({
          activeProjectId: null,
          currentTaskId: null,
          activeProjectName: null,
          graphData: null,
          selectedNodeId: null,
          activeFileContent: null,
          cachedDocsMarkdown: null,
          isFileLoading: false,
          ...INITIAL_OVERLAY_STATE,
        });
        return false;
      },

      fetchProjectIntelligence: async (projectId: string) => {
        const reqSeq = ++intelligenceReqSeq;
        set({ isIntelligenceLoading: true });
        try {
          const res = await apiFetch(endpoints.projectIntelligence(projectId));
          if (!res.ok) return;
          const payload: ProjectIntelligenceResponse = await res.json();
          if (reqSeq !== intelligenceReqSeq || get().activeProjectId !== projectId) {
            return;
          }
          set({
            intelligence: payload.intelligence,
            telemetry: payload.telemetry,
          });
        } catch {
          // Non-fatal: workspace graph remains usable without intelligence overlay
        } finally {
          if (reqSeq === intelligenceReqSeq) {
            set({ isIntelligenceLoading: false });
          }
        }
      },

      simulateBlastRadius: async (projectId: string, filepath: string) => {
        const reqSeq = ++blastRadiusReqSeq;
        set({
          graphOverlayMode: "blast_radius",
          blastRadiusTarget: filepath,
          isBlastRadiusLoading: true,
          blastRadiusError: null,
        });
        try {
          const res = await apiFetch(endpoints.projectImpact(projectId, filepath));
          if (reqSeq !== blastRadiusReqSeq || get().activeProjectId !== projectId) {
            return;
          }
          if (!res.ok) {
            const errBody = await res.json().catch(() => ({}));
            set({
              blastRadius: null,
              blastRadiusError:
                (typeof errBody.detail === "string" && errBody.detail) ||
                "Unable to compute blast radius for this file.",
            });
            return;
          }
          const report: BlastRadiusReport = await res.json();
          if (reqSeq !== blastRadiusReqSeq || get().activeProjectId !== projectId) {
            return;
          }
          set({
            blastRadius: report,
            blastRadiusTarget: filepath,
            blastRadiusError: null,
          });
        } catch {
          if (reqSeq === blastRadiusReqSeq) {
            set({
              blastRadius: null,
              blastRadiusError: "Could not connect to backend to compute blast radius.",
            });
          }
        } finally {
          if (reqSeq === blastRadiusReqSeq) {
            set({ isBlastRadiusLoading: false });
          }
        }
      },

      setGraphOverlayMode: (mode: GraphOverlayMode) => {
        if (mode === "standard") {
          set({
            graphOverlayMode: mode,
            activeCycleId: null,
            blastRadiusError: null,
          });
        } else {
          set({ graphOverlayMode: mode });
        }
      },

      setActiveCycleId: (cycleId: string | null) => set({ activeCycleId: cycleId }),

      clearBlastRadius: () => {
        blastRadiusReqSeq += 1;
        set({
          blastRadius: null,
          blastRadiusTarget: null,
          isBlastRadiusLoading: false,
          blastRadiusError: null,
          graphOverlayMode: "standard",
        });
      },
    }),
    {
      name: "docswarm-storage",
      partialize: (state) => ({
        uploadId: state.uploadId,
        currentTaskId: state.currentTaskId,
        activeProjectId: state.activeProjectId,
        activeProjectName: state.activeProjectName,
      }),
    }
  )
);
