"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";
import { TopAppBar } from "@/components/TopAppBar";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { RequireAuth } from "@/components/RequireAuth";
import { apiFetch, endpoints } from "@/lib/api";
import { useAuthStore } from "@/store/useAuthStore";
import { useStore } from "@/store/useStore";

function HomeContent() {
  const router = useRouter();
  const user = useAuthStore((s) => s.user);
  const [isUploading, setIsUploading] = useState(false);
  const [loadingStep, setLoadingStep] = useState<string>("");
  const [activeTab, setActiveTab] = useState<"zip" | "github">("zip");
  const [githubUrl, setGithubUrl] = useState("");
  const [openingId, setOpeningId] = useState<string | null>(null);
  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const {
    setGraphData,
    uploadId,
    projects,
    fetchProjects,
    loadProject,
  } = useStore();

  useEffect(() => {
    if (user) {
      void fetchProjects();
    }
  }, [user, fetchProjects]);

  useEffect(() => {
    return () => {
      if (pollTimerRef.current) {
        clearInterval(pollTimerRef.current);
      }
    };
  }, []);

  const pollTaskStatus = (taskId: string, projectName: string) => {
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
    }

    pollTimerRef.current = setInterval(async () => {
      try {
        const statusRes = await apiFetch(endpoints.status(taskId));
        if (!statusRes.ok) throw new Error("Failed to get status");
        const statusData = await statusRes.json();

        setLoadingStep(statusData.message || "Processing...");

        if (statusData.status === "completed") {
          if (pollTimerRef.current) clearInterval(pollTimerRef.current);
          pollTimerRef.current = null;
          setGraphData(statusData.result, taskId, projectName);
          setIsUploading(false);
          setLoadingStep("");
          toast.success("Repository analyzed successfully!");
          router.push("/dashboard");
        } else if (statusData.status === "failed") {
          if (pollTimerRef.current) clearInterval(pollTimerRef.current);
          pollTimerRef.current = null;
          toast.error(statusData.error || "Processing failed");
          setIsUploading(false);
          setLoadingStep("");
        }
      } catch (err) {
        if (pollTimerRef.current) clearInterval(pollTimerRef.current);
        pollTimerRef.current = null;
        console.error("Polling error:", err);
        toast.error("Error checking status.");
        setIsUploading(false);
        setLoadingStep("");
      }
    }, 2000);
  };

  const handleFileUpload = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;

    const projectName = file.name.replace(/\.zip$/i, "").trim() || "Uploaded Repository";
    setIsUploading(true);
    setLoadingStep("Uploading repository...");

    const formData = new FormData();
    formData.append("file", file);

    try {
      const response = await apiFetch(endpoints.upload, {
        method: "POST",
        body: formData,
      });
      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        setIsUploading(false);
        setLoadingStep("");
        toast.error(data.detail || data.error || "Upload failed");
        return;
      }

      if (data.task_id) {
        pollTaskStatus(data.task_id, projectName);
      } else {
        setIsUploading(false);
        setLoadingStep("");
        toast.error("No task ID returned");
      }
    } catch (error: unknown) {
      console.error("Error uploading file:", error);
      toast.error(error instanceof Error ? error.message : "Error uploading file. Make sure backend is running.");
      setIsUploading(false);
      setLoadingStep("");
    }
  };

  const handleGithubImport = async (e: React.FormEvent) => {
    e.preventDefault();
    const url = githubUrl.trim();
    if (!url) {
      toast.error("Please enter a GitHub URL");
      return;
    }

    const githubRegex = /^https:\/\/github\.com\/([a-zA-Z0-9_-]+)\/([a-zA-Z0-9_.-]+)\/?$/;
    const match = url.match(githubRegex);
    if (!match) {
      toast.error("Please enter a valid GitHub repository URL (e.g., https://github.com/owner/repo)");
      return;
    }

    const projectName = `${match[1]}/${match[2]}`;
    setIsUploading(true);
    setLoadingStep("Initializing GitHub import...");

    try {
      const response = await apiFetch(endpoints.importGithub, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        setIsUploading(false);
        setLoadingStep("");
        toast.error(data.detail || data.error || "GitHub import failed");
        return;
      }

      if (data.task_id) {
        pollTaskStatus(data.task_id, projectName);
      } else {
        setIsUploading(false);
        setLoadingStep("");
        toast.error("No task ID returned");
      }
    } catch (error: unknown) {
      console.error("Error importing from GitHub:", error);
      toast.error(error instanceof Error ? error.message : "Error importing from GitHub. Make sure backend is running.");
      setIsUploading(false);
      setLoadingStep("");
    }
  };

  const handleOpenRecent = async (projectId: string) => {
    setOpeningId(projectId);
    const ok = await loadProject(projectId);
    setOpeningId(null);
    if (ok) {
      router.push("/dashboard");
    } else {
      toast.error("Unable to open project.");
      void fetchProjects();
    }
  };

  const recentProjects = projects.filter((p) => p.status === "completed").slice(0, 4);

  return (
    <>
      <TopAppBar />
      <div className="flex-1 flex overflow-hidden relative pt-14">
        <main className="flex-1 flex flex-col h-full overflow-y-auto bg-surface">
          <ErrorBoundary sectionName="Upload Experience">
            <div className="flex-1 flex flex-col items-center justify-center px-4 py-10">
              <div className="p-8 border-2 border-dashed border-outline-variant rounded-xl flex flex-col items-center text-center bg-surface-bright max-w-[32rem] w-full shadow-sm">
                <span className="material-symbols-outlined text-[3rem] text-outline mb-4">
                  upload_file
                </span>
                <h2 className="font-h2 text-h2 text-on-surface mb-2">
                  Import Repository
                </h2>

                <div className="flex items-center justify-center bg-surface-container rounded-md p-1 mb-6 w-full max-w-[20rem] mx-auto">
                  <button
                    onClick={() => setActiveTab("zip")}
                    disabled={isUploading}
                    className={`flex-1 flex justify-center items-center text-center px-4 py-1.5 rounded text-sm font-medium transition-colors ${
                      activeTab === "zip"
                        ? "bg-primary text-on-primary shadow-sm"
                        : "text-on-surface-variant hover:text-on-surface"
                    }`}
                  >
                    Upload ZIP
                  </button>
                  <button
                    onClick={() => setActiveTab("github")}
                    disabled={isUploading}
                    className={`flex-1 flex justify-center items-center text-center px-4 py-1.5 rounded text-sm font-medium transition-colors ${
                      activeTab === "github"
                        ? "bg-primary text-on-primary shadow-sm"
                        : "text-on-surface-variant hover:text-on-surface"
                    }`}
                  >
                    GitHub URL
                  </button>
                </div>

                {activeTab === "zip" ? (
                  <>
                    <p className="font-body-md text-on-surface-variant mb-6">
                      Select a .zip file containing your codebase to generate the
                      architecture graph.
                    </p>
                    <label
                      className={`cursor-pointer bg-primary text-on-primary px-6 py-2 rounded-md font-ui-label text-ui-label transition-all duration-200 ${
                        isUploading
                          ? "opacity-75 pointer-events-none"
                          : "hover:scale-[1.02] active:scale-[0.98] hover:bg-on-primary-fixed-variant"
                      }`}
                    >
                      {isUploading ? (
                        <div className="flex items-center gap-2">
                          <span className="material-symbols-outlined animate-spin text-[1.1250rem]">
                            progress_activity
                          </span>
                          {loadingStep}
                        </div>
                      ) : (
                        "Select .zip File"
                      )}
                      <input
                        key={uploadId}
                        type="file"
                        accept=".zip"
                        className="hidden"
                        onChange={handleFileUpload}
                        disabled={isUploading}
                      />
                    </label>
                  </>
                ) : (
                  <>
                    <p className="font-body-md text-on-surface-variant mb-6">
                      Paste a public GitHub repository URL to import it directly.
                    </p>
                    <form onSubmit={handleGithubImport} className="flex flex-col w-full gap-4 items-center">
                      <input
                        type="url"
                        placeholder="https://github.com/owner/repository"
                        value={githubUrl}
                        onChange={(e) => setGithubUrl(e.target.value)}
                        disabled={isUploading}
                        required
                        className="w-full px-4 py-2 border border-outline-variant rounded-md bg-surface text-on-surface focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary"
                      />
                      <button
                        type="submit"
                        disabled={isUploading || !githubUrl.trim()}
                        className={`bg-primary text-on-primary px-6 py-2 rounded-md font-ui-label text-ui-label transition-all duration-200 ${
                          isUploading || !githubUrl.trim()
                            ? "opacity-75 pointer-events-none"
                            : "hover:scale-[1.02] active:scale-[0.98] hover:bg-on-primary-fixed-variant"
                        }`}
                      >
                        {isUploading ? (
                          <div className="flex items-center gap-2">
                            <span className="material-symbols-outlined animate-spin text-[1.1250rem]">
                              progress_activity
                            </span>
                            {loadingStep}
                          </div>
                        ) : (
                          "Import from GitHub"
                        )}
                      </button>
                    </form>
                  </>
                )}
              </div>

              {recentProjects.length > 0 && (
                <div className="w-full max-w-[44rem] mt-8">
                  <div className="flex items-center justify-between mb-3 px-1">
                    <h3 className="font-ui-label text-xs uppercase tracking-wider text-on-surface-variant">
                      Recent Projects
                    </h3>
                    <Link href="/projects" className="text-xs font-medium text-primary hover:underline">
                      View all
                    </Link>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    {recentProjects.map((project) => (
                      <button
                        key={project.id}
                        onClick={() => void handleOpenRecent(project.id)}
                        disabled={openingId === project.id || isUploading}
                        className="text-left bg-surface-bright border border-outline-variant hover:border-primary rounded-lg p-3.5 transition-colors flex items-center justify-between gap-3 shadow-sm disabled:opacity-60"
                      >
                        <div className="min-w-0">
                          <p className="text-sm font-medium text-on-surface truncate">
                            {project.name}
                          </p>
                          <p className="text-xs text-on-surface-variant mt-0.5">
                            {project.source_type === "github" ? "GitHub" : "ZIP"} &middot; {project.file_count} files
                          </p>
                        </div>
                        <span
                          className={`material-symbols-outlined text-[1.125rem] text-primary shrink-0 ${
                            openingId === project.id ? "animate-spin" : ""
                          }`}
                        >
                          {openingId === project.id ? "progress_activity" : "arrow_forward"}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </ErrorBoundary>
        </main>
      </div>
    </>
  );
}

export default function Home() {
  return (
    <RequireAuth>
      <HomeContent />
    </RequireAuth>
  );
}
