import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { ApiError, fetchPage, type PagePayload } from "./api";

type Boot = PagePayload<unknown> & { path: string };

/* Первая страница приходит вместе с HTML, чтобы не ждать второго запроса. */
let boot: Boot | null = (() => {
  const el = document.getElementById("boot-data");
  if (!el?.textContent) return null;
  try { return JSON.parse(el.textContent) as Boot; } catch { return null; }
})();

const cache = new Map<string, PagePayload<unknown>>();

export const dropPageCache = () => cache.clear();

type State<T> = { payload: PagePayload<T> | null; error: ApiError | null; loading: boolean; reload: () => void };

export function usePage<T>(url: string, cached = false): State<T> {
  const navigate = useNavigate();
  const [tick, setTick] = useState(0);
  const initial = useMemo(() => {
    if (boot && boot.path === url) {
      const payload = boot as PagePayload<T>;
      boot = null;
      if (cached) cache.set(url, payload as PagePayload<unknown>);
      return payload;
    }
    return cached ? ((cache.get(url) as PagePayload<T> | undefined) ?? null) : null;
  }, [url, cached]);
  const [state, setState] = useState<{ url: string; payload: PagePayload<T> | null; error: ApiError | null }>({ url, payload: initial, error: null });

  useEffect(() => {
    if (initial && tick === 0) {
      setState({ url, payload: initial, error: null });
      return;
    }
    const controller = new AbortController();
    setState((prev) => ({ url, payload: prev.url === url ? prev.payload : null, error: null }));
    fetchPage<T>(url, controller.signal)
      .then((payload) => {
        if (payload.redirected) { navigate(payload.redirected, { replace: true }); return; }
        if (cached) cache.set(url, payload as PagePayload<unknown>);
        setState({ url, payload, error: null });
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        setState({ url, payload: null, error: error instanceof ApiError ? error : new ApiError("Страница не открылась. Попробуйте ещё раз.") });
      });
    return () => controller.abort();
  }, [url, tick, initial, cached, navigate]);

  useEffect(() => {
    if (state.payload?.title && state.url === url) document.title = state.payload.title;
  }, [state.payload, state.url, url]);

  const current = state.url === url ? state : { payload: initial, error: null };
  return { payload: current.payload, error: current.error, loading: !current.payload && !current.error, reload: () => setTick((n) => n + 1) };
}

export function useCurrentUrl() {
  const { pathname, search } = useLocation();
  return pathname + search;
}

export function useTitle(title: string) {
  useEffect(() => { document.title = title + " · Лига-Документы"; }, [title]);
}
