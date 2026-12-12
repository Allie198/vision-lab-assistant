import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, type ReactNode } from "react";

import { api, SIGNED_OUT, type User } from "@/api/client";

import { SignIn } from "./SignIn";

type SessionValue = { user: User; signOut: () => Promise<void> };

const SessionContext = createContext<SessionValue | null>(null);

export function useSession(): SessionValue {
  const s = useContext(SessionContext);
  if (!s) throw new Error("useSession outside <SessionGate>");
  return s;
}

/** Shows the sign-in screen until someone is signed in, then the app with their session. */
export function SessionGate({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const status = useQuery({ queryKey: ["auth"], queryFn: api.status, staleTime: Infinity });

  // nothing of the last person's stays in the cache, then ask again who is signed in
  const reset = useCallback(() => {
    qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
    void qc.invalidateQueries({ queryKey: ["auth"] });
  }, [qc]);

  useEffect(() => {
    const ended = () => reset();
    window.addEventListener(SIGNED_OUT, ended);
    return () => window.removeEventListener(SIGNED_OUT, ended);
  }, [reset]);

  if (status.isPending) {
    return <div className="grid min-h-svh place-items-center"><Loader2 className="text-muted-foreground animate-spin" /></div>;
  }
  if (status.isError) {
    return <p className="text-destructive p-6 text-sm">Sunucuya ulaşılamadı: {status.error.message}</p>;
  }
  const user = status.data.user;
  if (!user) {
    return <SignIn needsInvite={status.data.needs_invite} onSignedIn={reset} />;
  }

  const signOut = async () => {
    await api.logout().catch(() => undefined);
    window.dispatchEvent(new Event(SIGNED_OUT));
  };
  return <SessionContext.Provider value={{ user, signOut }}>{children}</SessionContext.Provider>;
}
