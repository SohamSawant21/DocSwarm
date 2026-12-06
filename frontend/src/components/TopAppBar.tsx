"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuthStore } from "@/store/useAuthStore";
import { useStore } from "@/store/useStore";

function getInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "U";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

export function TopAppBar({ onReset }: { onReset?: () => void }) {
  const router = useRouter();
  const user = useAuthStore((s) => s.user);
  const isHydrated = useAuthStore((s) => s.isHydrated);
  const logout = useAuthStore((s) => s.logout);
  const activeProjectName = useStore((s) => s.activeProjectName);

  const handleLogout = async () => {
    await logout();
    router.replace("/login");
  };

  return (
    <header className="fixed top-0 inset-x-0 border-b border-outline-variant flex justify-between items-center w-full px-6 md:px-8 h-14 bg-surface z-50">
      <div className="flex items-center gap-4 min-w-0">
        <Link
          href={user ? "/" : "/login"}
          className="text-xl font-semibold font-display tracking-tight text-on-surface hover:text-primary transition-colors"
        >
          DocSwarm
        </Link>
        {user && activeProjectName && (
          <span className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-md bg-surface-container border border-outline-variant text-xs text-on-surface-variant truncate max-w-[16rem]">
            <span className="material-symbols-outlined text-[0.95rem] text-primary">folder</span>
            <span className="truncate">{activeProjectName}</span>
          </span>
        )}
      </div>

      <div className="flex items-center gap-2.5">
        {user ? (
          <>
            <Link
              href="/projects"
              className="px-3 py-1.5 rounded-md font-ui-label text-[0.8125rem] text-on-surface-variant hover:text-on-surface hover:bg-surface-variant transition-colors flex items-center gap-1.5"
            >
              <span className="material-symbols-outlined text-[1rem]">folder_open</span>
              <span className="hidden sm:inline">My Projects</span>
            </Link>

            {onReset ? (
              <button
                onClick={onReset}
                className="bg-primary text-on-primary hover:bg-on-primary-fixed-variant transition-colors px-3.5 py-1.5 rounded-md font-ui-label text-[0.8125rem] flex items-center gap-1.5 shadow-sm"
              >
                <span className="material-symbols-outlined text-[1rem]">upload_file</span>
                <span className="hidden md:inline">Upload New Repository</span>
              </button>
            ) : (
              <Link
                href="/"
                className="bg-primary text-on-primary hover:bg-on-primary-fixed-variant transition-colors px-3.5 py-1.5 rounded-md font-ui-label text-[0.8125rem] flex items-center gap-1.5 shadow-sm"
              >
                <span className="material-symbols-outlined text-[1rem]">upload_file</span>
                <span className="hidden md:inline">New Repository</span>
              </Link>
            )}

            <div className="h-5 w-px bg-outline-variant mx-1 hidden sm:block" />

            <div className="hidden sm:flex items-center gap-2 pl-1">
              <div
                className="w-7 h-7 rounded-full bg-primary-fixed text-on-primary-fixed text-xs font-semibold flex items-center justify-center border border-primary/20"
                title={user.email}
              >
                {getInitials(user.full_name)}
              </div>
              <span className="text-xs font-medium text-on-surface max-w-[9rem] truncate">
                {user.full_name}
              </span>
            </div>

            <button
              onClick={() => void handleLogout()}
              className="px-3 py-1.5 rounded-md border border-outline-variant text-[0.8125rem] font-ui-label text-on-surface-variant hover:text-error hover:border-error/40 transition-colors flex items-center gap-1"
              title="Sign Out"
            >
              <span className="material-symbols-outlined text-[1rem]">logout</span>
              <span className="hidden sm:inline">Sign Out</span>
            </button>
          </>
        ) : isHydrated ? (
          <>
            <Link
              href="/cli"
              className="px-3 py-1.5 rounded-md font-ui-label text-[0.8125rem] text-on-surface-variant hover:text-on-surface hover:bg-surface-variant transition-colors"
            >
              CLI
            </Link>
            <Link
              href="/login"
              className="px-3.5 py-1.5 rounded-md border border-outline-variant font-ui-label text-[0.8125rem] text-on-surface hover:bg-surface-variant transition-colors"
            >
              Sign In
            </Link>
            <Link
              href="/signup"
              className="px-3.5 py-1.5 rounded-md bg-primary text-on-primary hover:bg-on-primary-fixed-variant font-ui-label text-[0.8125rem] transition-colors shadow-sm"
            >
              Sign Up
            </Link>
          </>
        ) : null}
      </div>
    </header>
  );
}
