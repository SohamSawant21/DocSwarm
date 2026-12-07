"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";
import { TopAppBar } from "@/components/TopAppBar";
import { SideNav } from "@/components/SideNav";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { RequireAuth } from "@/components/RequireAuth";
import { useStore } from "@/store/useStore";

function formatTimestamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function getStatusBadgeClass(status: string): string {
  if (status === "completed") return "bg-primary/10 text-primary border-primary/20";
  if (status === "failed") return "bg-error-container text-on-error-container border-error/20";
  return "bg-surface-container-high text-on-surface-variant border-outline-variant";
}

function ProjectsContent() {
  const router = useRouter();
  const {
    projects,
    isProjectsLoading,
    activeProjectId,
    fetchProjects,
    loadProject,
    deleteProject,
  } = useStore();

  const [openingId, setOpeningId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  useEffect(() => {
    void fetchProjects();
  }, [fetchProjects]);

  const handleOpen = async (projectId: string) => {
    setOpeningId(projectId);
    const ok = await loadProject(projectId);
    setOpeningId(null);

    if (ok) {
      router.push("/dashboard");
    } else {
      toast.error("Unable to open project. Its workspace may be missing or incomplete.");
      void fetchProjects();
    }
  };

  const handleDelete = async (projectId: string) => {
    setDeletingId(projectId);
    const ok = await deleteProject(projectId);
    setDeletingId(null);
    setConfirmDeleteId(null);

    if (ok) {
      toast.success("Project deleted.");
    } else {
      toast.error("Failed to delete project.");
    }
  };

  return (
    <>
      <TopAppBar />
      <div className="flex-1 flex overflow-hidden relative pt-14">
        <SideNav />
        <main className="flex-1 ml-16 overflow-y-auto bg-surface-container p-8">
          <ErrorBoundary sectionName="Projects Manager">
            <div className="max-w-5xl mx-auto pb-20">
              <div className="flex flex-wrap items-center justify-between gap-4 mb-8">
                <div>
                  <h1 className="text-3xl font-display font-bold text-on-surface">My Projects</h1>
                  <p className="text-on-surface-variant mt-1">
                    Reopen saved dependency graphs, generated docs, and conversation histories.
                  </p>
                </div>
                <Link
                  href="/"
                  className="bg-primary text-on-primary px-5 py-2.5 rounded-md font-ui-label text-ui-label hover:bg-on-primary-fixed-variant transition-colors flex items-center gap-2 shadow-sm"
                >
                  <span className="material-symbols-outlined text-[1.125rem]">add</span>
                  New Repository
                </Link>
              </div>

              {isProjectsLoading && projects.length === 0 ? (
                <div className="bg-surface-bright rounded-xl border border-outline-variant p-12 flex flex-col items-center justify-center">
                  <span className="material-symbols-outlined animate-spin text-[2.5rem] text-primary mb-3">
                    progress_activity
                  </span>
                  <p className="text-on-surface-variant">Loading your projects...</p>
                </div>
              ) : projects.length === 0 ? (
                <div className="bg-surface-bright rounded-xl border border-outline-variant px-8 py-12 text-center flex flex-col items-center justify-center">
                  <span className="material-symbols-outlined text-[3.5rem] text-outline mb-3">
                    folder_open
                  </span>
                  <h2 className="font-h2 text-h2 text-on-surface mb-2">No saved projects yet</h2>
                  <p className="text-on-surface-variant w-full max-w-[32rem] text-center leading-relaxed mb-6">
                    Upload a{" "}
                    <code className="font-code text-xs bg-surface-container px-1.5 py-0.5 rounded border border-outline-variant text-on-surface">
                      .zip
                    </code>{" "}
                    archive or import a public GitHub repository to create your first persistent workspace.
                  </p>
                  <Link
                    href="/"
                    className="bg-primary text-on-primary px-5 py-2.5 rounded-md font-ui-label text-ui-label hover:bg-on-primary-fixed-variant transition-colors"
                  >
                    Import Repository
                  </Link>
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {projects.map((project) => {
                    const isActive = activeProjectId === project.id;
                    const isOpening = openingId === project.id;
                    const isDeleting = deletingId === project.id;
                    const isConfirming = confirmDeleteId === project.id;

                    return (
                      <div
                        key={project.id}
                        className={`bg-surface-bright rounded-xl border p-5 shadow-sm flex flex-col justify-between transition-colors ${
                          isActive ? "border-primary ring-1 ring-primary/20" : "border-outline-variant"
                        }`}
                      >
                        <div>
                          <div className="flex items-start justify-between gap-3 mb-3">
                            <div className="min-w-0">
                              <div className="flex items-center gap-2 flex-wrap">
                                <h2 className="text-lg font-semibold text-on-surface truncate">
                                  {project.name}
                                </h2>
                                {isActive && (
                                  <span className="px-2 py-0.5 text-[0.75rem] font-medium rounded bg-primary-fixed text-on-primary-fixed">
                                    Active
                                  </span>
                                )}
                              </div>
                              {project.source_url && (
                                <p className="text-xs text-on-surface-variant truncate mt-0.5 font-code">
                                  {project.source_url}
                                </p>
                              )}
                            </div>

                            <div className="flex items-center gap-1.5 shrink-0">
                              <span className="px-2 py-0.5 text-xs font-medium rounded border border-outline-variant bg-surface-container text-on-surface-variant uppercase">
                                {project.source_type === "github" ? "GitHub" : "ZIP"}
                              </span>
                              <span
                                className={`px-2 py-0.5 text-xs font-medium rounded border capitalize ${getStatusBadgeClass(
                                  project.status
                                )}`}
                              >
                                {project.status}
                              </span>
                            </div>
                          </div>

                          <div className="flex items-center gap-4 text-xs text-on-surface-variant mb-4">
                            <span className="flex items-center gap-1">
                              <span className="material-symbols-outlined text-[0.95rem]">description</span>
                              {project.file_count} files
                            </span>
                            <span className="flex items-center gap-1">
                              <span className="material-symbols-outlined text-[0.95rem]">schedule</span>
                              {formatTimestamp(project.last_accessed)}
                            </span>
                          </div>

                          {project.status === "failed" && project.error && (
                            <p className="text-xs text-on-error-container bg-error-container/60 border border-error/20 rounded px-2.5 py-1.5 mb-4">
                              {project.error}
                            </p>
                          )}
                        </div>

                        <div className="pt-3 border-t border-outline-variant/60 flex items-center justify-between gap-2">
                          {project.status === "completed" ? (
                            <button
                              onClick={() => void handleOpen(project.id)}
                              disabled={isOpening || isDeleting}
                              className="bg-primary text-on-primary px-4 py-1.5 rounded-md font-ui-label text-xs hover:bg-on-primary-fixed-variant transition-colors flex items-center gap-1.5 disabled:opacity-60"
                            >
                              <span
                                className={`material-symbols-outlined text-[1rem] ${
                                  isOpening ? "animate-spin" : ""
                                }`}
                              >
                                {isOpening ? "progress_activity" : "open_in_new"}
                              </span>
                              {isOpening ? "Opening..." : "Open"}
                            </button>
                          ) : (
                            <span className="text-xs text-on-surface-variant italic">
                              {project.message || "Unavailable"}
                            </span>
                          )}

                          {isConfirming ? (
                            <div className="flex items-center gap-2">
                              <button
                                onClick={() => void handleDelete(project.id)}
                                disabled={isDeleting}
                                className="px-3 py-1.5 rounded-md bg-error text-on-error text-xs font-medium hover:opacity-90 disabled:opacity-60"
                              >
                                {isDeleting ? "Deleting..." : "Confirm"}
                              </button>
                              <button
                                onClick={() => setConfirmDeleteId(null)}
                                disabled={isDeleting}
                                className="px-2.5 py-1.5 rounded-md border border-outline-variant text-xs text-on-surface-variant hover:text-on-surface"
                              >
                                Cancel
                              </button>
                            </div>
                          ) : (
                            <button
                              onClick={() => setConfirmDeleteId(project.id)}
                              disabled={isOpening || isDeleting}
                              className="px-3 py-1.5 rounded-md border border-outline-variant text-xs text-on-surface-variant hover:text-error hover:border-error/40 transition-colors flex items-center gap-1"
                            >
                              <span className="material-symbols-outlined text-[0.95rem]">delete</span>
                              Delete
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </ErrorBoundary>
        </main>
      </div>
    </>
  );
}

export default function ProjectsPage() {
  return (
    <RequireAuth>
      <ProjectsContent />
    </RequireAuth>
  );
}
