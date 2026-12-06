import { create } from "zustand";
import { persist } from "zustand/middleware";
import { apiFetch, endpoints } from "@/lib/api";
import type {
  FileAuditResult,
  HydratedProjectResponse,
  ProjectSummary,
  UploadResponse,
} from "@/types";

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

      setGraphData: (data, taskId, projectName) => {
        set((state) => ({
          graphData: data,
          activeProjectId: data?.session_id ?? null,
          currentTaskId: taskId ?? state.currentTaskId,
          activeProjectName: projectName !== undefined ? projectName : state.activeProjectName,
          selectedNodeId: null,
          activeFileContent: null,
          cachedDocsMarkdown: null,
          uploadId: state.uploadId + 1,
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

      resetWorkspace: () =>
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
        })),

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
              set((state) => ({
                graphData: result,
                activeProjectId: result.session_id,
                selectedNodeId: null,
                activeFileContent: null,
                cachedDocsMarkdown: null,
                uploadId: state.uploadId + 1,
              }));
              return true;
            }
          } catch {
            // Fall through to clean reset
          } finally {
            set({ isRestoring: false });
          }
        }

        set({
          activeProjectId: null,
          currentTaskId: null,
          activeProjectName: null,
          graphData: null,
          selectedNodeId: null,
          activeFileContent: null,
          cachedDocsMarkdown: null,
          isFileLoading: false,
        });
        return false;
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
