import { create } from "zustand";
import { endpoints } from "@/lib/api";
import { useStore } from "@/store/useStore";
import type { AuthResponse, User } from "@/types";

interface AuthState {
  user: User | null;
  accessToken: string | null;
  isHydrated: boolean;
  isAuthLoading: boolean;

  hydrateAuth: () => Promise<void>;
  refreshAccessToken: () => Promise<string | null>;
  login: (email: string, password: string) => Promise<void>;
  signup: (fullName: string, email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  clearAuth: () => void;
}

// Single-flight lock ensures concurrent 401s share one rotating refresh request
let refreshPromise: Promise<string | null> | null = null;

export const useAuthStore = create<AuthState>()((set, get) => ({
  user: null,
  accessToken: null,
  isHydrated: false,
  isAuthLoading: false,

  hydrateAuth: async () => {
    if (get().isHydrated) return;
    try {
      await get().refreshAccessToken();
    } finally {
      set({ isHydrated: true });
    }
  },

  refreshAccessToken: async () => {
    if (refreshPromise) {
      return refreshPromise;
    }

    refreshPromise = (async () => {
      try {
        const res = await fetch(endpoints.authRefresh, {
          method: "POST",
          credentials: "include",
        });

        if (!res.ok) {
          set({ user: null, accessToken: null });
          return null;
        }

        const data: AuthResponse = await res.json();
        set({
          user: data.user,
          accessToken: data.access_token,
        });
        return data.access_token;
      } catch {
        set({ user: null, accessToken: null });
        return null;
      } finally {
        refreshPromise = null;
      }
    })();

    return refreshPromise;
  },

  login: async (email: string, password: string) => {
    set({ isAuthLoading: true });
    try {
      const res = await fetch(endpoints.authLogin, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ email, password }),
      });

      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || "Invalid email or password");
      }

      const authData = data as AuthResponse;
      set({
        user: authData.user,
        accessToken: authData.access_token,
        isHydrated: true,
      });
    } finally {
      set({ isAuthLoading: false });
    }
  },

  signup: async (fullName: string, email: string, password: string) => {
    set({ isAuthLoading: true });
    try {
      const res = await fetch(endpoints.authSignup, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ full_name: fullName, email, password }),
      });

      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || "Signup failed");
      }

      const authData = data as AuthResponse;
      useStore.getState().resetWorkspace();
      set({
        user: authData.user,
        accessToken: authData.access_token,
        isHydrated: true,
      });
    } finally {
      set({ isAuthLoading: false });
    }
  },

  logout: async () => {
    try {
      await fetch(endpoints.authLogout, {
        method: "POST",
        credentials: "include",
      });
    } catch {
      // Ignore network errors during logout
    }

    set({ user: null, accessToken: null });
    useStore.getState().resetWorkspace();
    if (typeof window !== "undefined") {
      try {
        window.localStorage.removeItem("docswarm-storage");
      } catch {
        // Ignore storage errors
      }
    }
  },

  clearAuth: () => {
    set({ user: null, accessToken: null });
    useStore.getState().resetWorkspace();
  },
}));
