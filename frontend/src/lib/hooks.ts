import { useEffect, useRef, useState } from "react";
import { ApiError } from "./api";

/* Пока на телефоне внизу закреплена панель действия, кнопка «Помощь» поднимается над ней. */
export function useBottomBar(active: boolean) {
  useEffect(() => {
    if (!active) return;
    document.documentElement.dataset.bottomBar = "1";
    return () => { delete document.documentElement.dataset.bottomBar; };
  }, [active]);
}

export function useFieldErrors() {
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [general, setGeneral] = useState("");
  return {
    errors,
    general,
    clear: () => { setErrors({}); setGeneral(""); },
    clearField: (key: string) => setErrors((prev) => {
      if (!prev[key]) return prev;
      const next = { ...prev };
      delete next[key];
      return next;
    }),
    /* Ошибки полей показываются под полями, остальное отдельной строкой у кнопки. */
    take: (error: unknown) => {
      const e = error instanceof ApiError ? error : new ApiError("Не получилось выполнить действие. Попробуйте ещё раз.");
      setErrors(e.fields);
      setGeneral(Object.keys(e.fields).length ? "" : e.message);
      if (Object.keys(e.fields).length) {
        requestAnimationFrame(() => {
          const first = document.querySelector<HTMLElement>("[aria-invalid='true']");
          first?.focus();
        });
      }
      return e;
    },
  };
}

/* Сколько секунд идёт долгая операция. */
export function useElapsed(active: boolean) {
  const [seconds, setSeconds] = useState(0);
  const started = useRef(0);
  useEffect(() => {
    if (!active) { setSeconds(0); return; }
    started.current = Date.now();
    const timer = setInterval(() => setSeconds(Math.round((Date.now() - started.current) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [active]);
  return seconds;
}
