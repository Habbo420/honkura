import { createContext, useContext, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, type User } from "./api";
import { forgetAll } from "./offline";

type AuthState = {
  user: User | null;
  loading: boolean;
  needsSetup: boolean;
  refresh: () => Promise<void>;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const me = useQuery({
    queryKey: ["me"],
    queryFn: async () => {
      try {
        return await api<User>("/auth/me");
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
    staleTime: 60_000,
    retry: false,
  });
  const setup = useQuery({
    queryKey: ["setup"],
    queryFn: () => api<{ needs_setup: boolean }>("/auth/setup"),
    enabled: me.data === null,
  });

  const value: AuthState = {
    user: me.data ?? null,
    loading: me.isLoading || (me.data === null && setup.isLoading),
    needsSetup: !!setup.data?.needs_setup,
    refresh: async () => {
      await qc.invalidateQueries({ queryKey: ["me"] });
      await qc.invalidateQueries({ queryKey: ["setup"] });
    },
    logout: async () => {
      await api("/auth/logout", { method: "POST" }).catch(() => undefined);
      await forgetAll();  // saved titles belong to the person who saved them
      qc.setQueryData(["me"], null);
      window.location.replace("/");  // a fresh page: always lands on the login screen, nothing left over from the last account
    },
  };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
