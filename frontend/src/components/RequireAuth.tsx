"use client";

import { useEffect } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useAuthStore } from "@/store/useAuthStore";

export function RequireAuth({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const user = useAuthStore((state) => state.user);
  const isHydrated = useAuthStore((state) => state.isHydrated);

  useEffect(() => {
    if (isHydrated && !user) {
      const next = pathname && pathname.startsWith("/") ? pathname : "/";
      router.replace(`/login?next=${encodeURIComponent(next)}`);
    }
  }, [isHydrated, user, pathname, router]);

  if (!isHydrated) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center bg-surface h-screen">
        <span className="material-symbols-outlined animate-spin text-[2.5rem] text-primary mb-3">
          progress_activity
        </span>
        <p className="font-body-md text-on-surface-variant">Loading workspace...</p>
      </div>
    );
  }

  if (!user) {
    return null;
  }

  return <>{children}</>;
}
