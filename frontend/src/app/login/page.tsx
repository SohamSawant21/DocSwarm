"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { TopAppBar } from "@/components/TopAppBar";
import { useAuthStore } from "@/store/useAuthStore";
import toast from "react-hot-toast";

function getSafeNextPath(rawNext: string | null): string {
  if (rawNext && rawNext.startsWith("/") && !rawNext.startsWith("//")) {
    return rawNext;
  }
  return "/";
}

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const safeNext = getSafeNextPath(searchParams.get("next"));

  const user = useAuthStore((s) => s.user);
  const isHydrated = useAuthStore((s) => s.isHydrated);
  const isAuthLoading = useAuthStore((s) => s.isAuthLoading);
  const login = useAuthStore((s) => s.login);

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    if (isHydrated && user) {
      router.replace(safeNext);
    }
  }, [isHydrated, user, safeNext, router]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);

    if (!email.trim() || !password) {
      setErrorMessage("Please enter your email and password.");
      return;
    }

    try {
      await login(email.trim(), password);
      toast.success("Signed in successfully!");
      router.replace(safeNext);
    } catch (err: unknown) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to sign in.");
    }
  };

  if (!isHydrated || user) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center bg-surface">
        <span className="material-symbols-outlined animate-spin text-[2.5rem] text-primary">
          progress_activity
        </span>
      </div>
    );
  }

  return (
    <div className="flex-1 flex items-center justify-center bg-surface px-4 py-10 overflow-y-auto">
      <div className="w-full max-w-[28rem] bg-surface-bright border border-outline-variant rounded-xl p-8 shadow-sm animate-fade-in">
        <div className="mb-6 text-center">
          <div className="w-12 h-12 rounded-full bg-primary-fixed text-on-primary-fixed flex items-center justify-center mx-auto mb-3">
            <span className="material-symbols-outlined text-[1.5rem]">lock_open</span>
          </div>
          <h1 className="font-h2 text-h2 text-on-surface">Sign in to DocSwarm</h1>
          <p className="font-body-md text-on-surface-variant text-sm mt-1">
            Access your saved architecture graphs, docs, and AI chats.
          </p>
        </div>

        {errorMessage && (
          <div
            role="alert"
            className="mb-5 px-4 py-3 rounded-md bg-error-container text-on-error-container border border-error/20 text-sm flex items-start gap-2"
          >
            <span className="material-symbols-outlined text-[1.125rem] mt-0.5 shrink-0">
              error
            </span>
            <span>{errorMessage}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="login-email" className="block font-ui-label text-ui-label text-on-surface mb-1.5">
              Email
            </label>
            <input
              id="login-email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              disabled={isAuthLoading}
              placeholder="you@example.com"
              className="w-full px-3.5 py-2.5 border border-outline-variant rounded-md bg-surface text-on-surface text-sm focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary"
            />
          </div>

          <div>
            <label htmlFor="login-password" className="block font-ui-label text-ui-label text-on-surface mb-1.5">
              Password
            </label>
            <div className="relative">
              <input
                id="login-password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={isAuthLoading}
                placeholder="Enter your password"
                className="w-full px-3.5 py-2.5 pr-11 border border-outline-variant rounded-md bg-surface text-on-surface text-sm focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary"
              />
              <button
                type="button"
                onClick={() => setShowPassword((prev) => !prev)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-outline hover:text-on-surface p-1"
                aria-label={showPassword ? "Hide password" : "Show password"}
              >
                <span className="material-symbols-outlined text-[1.125rem]">
                  {showPassword ? "visibility_off" : "visibility"}
                </span>
              </button>
            </div>
          </div>

          <button
            type="submit"
            disabled={isAuthLoading}
            className="w-full mt-2 bg-primary text-on-primary py-2.5 px-4 rounded-md font-ui-label text-ui-label hover:bg-on-primary-fixed-variant transition-colors flex items-center justify-center gap-2 disabled:opacity-70"
          >
            {isAuthLoading ? (
              <>
                <span className="material-symbols-outlined animate-spin text-[1.125rem]">
                  progress_activity
                </span>
                Signing in...
              </>
            ) : (
              "Sign In"
            )}
          </button>
        </form>

        <p className="mt-6 text-center text-sm text-on-surface-variant">
          Don&apos;t have an account?{" "}
          <Link
            href={safeNext !== "/" ? `/signup?next=${encodeURIComponent(safeNext)}` : "/signup"}
            className="text-primary font-medium hover:underline"
          >
            Create one
          </Link>
        </p>
      </div>
    </div>
  );
}

export default function LoginPage() {
  return (
    <>
      <TopAppBar />
      <div className="flex-1 flex overflow-hidden relative pt-14">
        <Suspense
          fallback={
            <div className="flex-1 flex items-center justify-center bg-surface">
              <span className="material-symbols-outlined animate-spin text-[2.5rem] text-primary">
                progress_activity
              </span>
            </div>
          }
        >
          <LoginForm />
        </Suspense>
      </div>
    </>
  );
}
