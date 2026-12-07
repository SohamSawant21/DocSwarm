import { useAuthStore } from "@/store/useAuthStore";

export const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export const endpoints = {
  upload: `${API_BASE_URL}/api/upload`,
  importGithub: `${API_BASE_URL}/api/import-github`,
  chat: `${API_BASE_URL}/api/chat`,
  status: (taskId: string) => `${API_BASE_URL}/api/status/${encodeURIComponent(taskId)}`,
  fileContent: (sessionId: string, filepath: string) =>
    `${API_BASE_URL}/api/file/${encodeURIComponent(sessionId)}?filepath=${encodeURIComponent(filepath)}`,
  generateDocs: `${API_BASE_URL}/api/generate-docs`,
  authSignup: `${API_BASE_URL}/api/auth/signup`,
  authLogin: `${API_BASE_URL}/api/auth/login`,
  authRefresh: `${API_BASE_URL}/api/auth/refresh`,
  authLogout: `${API_BASE_URL}/api/auth/logout`,
  authMe: `${API_BASE_URL}/api/auth/me`,
  projects: `${API_BASE_URL}/api/projects`,
  projectById: (projectId: string) => `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}`,
  projectMessages: (projectId: string) => `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/messages`,
  projectIntelligence: (projectId: string) =>
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/intelligence`,
  projectImpact: (projectId: string, filepath: string) =>
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/impact?filepath=${encodeURIComponent(filepath)}`,
};

export async function apiFetch(
  input: string,
  init: RequestInit = {},
  retryOnUnauthorized: boolean = true
): Promise<Response> {
  const { accessToken } = useAuthStore.getState();
  const headers = new Headers(init.headers);

  if (accessToken) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }

  // Let the browser set multipart boundaries automatically for FormData payloads
  if (init.body instanceof FormData && headers.has("Content-Type")) {
    headers.delete("Content-Type");
  }

  const response = await fetch(input, {
    ...init,
    headers,
    credentials: "include",
  });

  if (response.status === 401 && retryOnUnauthorized) {
    const newToken = await useAuthStore.getState().refreshAccessToken();
    if (newToken) {
      return apiFetch(input, init, false);
    }
    useAuthStore.getState().clearAuth();
  }

  return response;
}
