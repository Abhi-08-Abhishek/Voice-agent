"use client";

import React, { createContext, useCallback, useContext, useEffect } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useAuth as useClerkAuth, useClerk } from "@clerk/nextjs";
import { useAppDispatch, useAppSelector } from "@/store/hooks";
import { fetchCurrentUser, resetAuthState } from "@/store/slices/authSlice";
import type { Organization, User } from "@/lib/types";

interface AuthContextValue {
  user: User | null;
  organization: Organization | null;
  loading: boolean;
  refreshMe: () => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue>({
  user: null,
  organization: null,
  loading: true,
  refreshMe: async () => {},
  logout: () => {},
});

const PUBLIC_PATHS = ["/login", "/register"];

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const dispatch = useAppDispatch();
  const { user, organization, loading: reduxLoading } = useAppSelector((state) => state.auth);
  const router = useRouter();
  const pathname = usePathname();
  const { isLoaded: clerkLoaded, isSignedIn } = useClerkAuth();
  const { signOut } = useClerk();

  const refreshMe = useCallback(async () => {
    await dispatch(fetchCurrentUser());
  }, [dispatch]);

  // Synchronize when Clerk status loads or changes
  useEffect(() => {
    if (clerkLoaded && isSignedIn) {
      void refreshMe();
    }
  }, [clerkLoaded, isSignedIn, refreshMe]);

  const loading = !clerkLoaded || (isSignedIn && reduxLoading && !user);

  useEffect(() => {
    if (!loading && !user && !isSignedIn && !PUBLIC_PATHS.some((p) => pathname.startsWith(p))) {
      router.replace("/login");
    }
  }, [loading, user, isSignedIn, pathname, router]);

  const logout = useCallback(async () => {
    dispatch(resetAuthState());
    try {
      await signOut();
    } catch {
      // ignore
    }
    router.push("/login");
  }, [dispatch, signOut, router]);

  return (
    <AuthContext.Provider value={{ user, organization, loading, refreshMe, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
