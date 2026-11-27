import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "./api";
import { dropPageCache } from "./page";
import type { Me, Meta } from "./types";

type Session = {
  meta: Meta | null;
  me: Me | null;
  ready: boolean;
  refresh: () => Promise<Meta | null>;
  setMe: (me: Me | null) => void;
  logout: () => Promise<void>;
};

const Context = createContext<Session | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [ready, setReady] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const next = await api<Meta>("meta");
      setMeta(next);
      return next;
    } catch {
      return null;
    } finally {
      setReady(true);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const value = useMemo<Session>(() => ({
    meta,
    me: meta?.me ?? null,
    ready,
    refresh,
    setMe: (me) => { dropPageCache(); setMeta((prev) => (prev ? { ...prev, me } : prev)); },
    logout: async () => {
      try { await api("auth/logout", {}); } catch { /* всё равно выходим */ }
      location.href = "/";
    },
  }), [meta, ready, refresh]);

  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useSession() {
  const value = useContext(Context);
  if (!value) throw new Error("useSession вне SessionProvider");
  return value;
}
