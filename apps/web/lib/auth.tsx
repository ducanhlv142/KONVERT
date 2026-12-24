"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

import { SIGNED_OUT, getMe, logout, type Me } from "@/lib/api";

/** Why the last sign-in did not work, as told by the server in `/?login=...`. */
export type LoginProblem = "failed" | "cancelled" | "not_allowed";
const PROBLEMS: readonly string[] = ["failed", "cancelled", "not_allowed"];

type Auth = { me: Me | null; problem: LoginProblem | null; mustSignIn: boolean; signOut: () => Promise<void> };
const AuthContext = createContext<Auth>({ me: null, problem: null, mustSignIn: false, signOut: async () => {} });

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [problem, setProblem] = useState<LoginProblem | null>(null);

  useEffect(() => {
    const load = () => {
      getMe().then(setMe).catch(() => {}); // the page itself reports an unreachable server
    };
    load();
    const url = new URL(window.location.href);
    const reason = url.searchParams.get("login");
    if (reason) {
      if (PROBLEMS.includes(reason)) setProblem(reason as LoginProblem);
      url.searchParams.delete("login");
      window.history.replaceState(null, "", url);
    }
    window.addEventListener(SIGNED_OUT, load);
    return () => window.removeEventListener(SIGNED_OUT, load);
  }, []);

  const signOut = useCallback(async () => {
    await logout();
    window.location.reload(); // drops everything of this user from the page
  }, []);

  const mustSignIn = me !== null && me.login_required && me.user === null;
  return <AuthContext.Provider value={{ me, problem, mustSignIn, signOut }}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);
