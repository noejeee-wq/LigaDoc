import clsx from "clsx";
import { Check, Monitor, Moon, Sun } from "lucide-react";
import { useEffect, useRef, useState } from "react";

/* Тема сайта, как в приложении LIGA Harness: «Как в системе», светлая и тёмная.
   Выбор хранится в этом браузере (liga-theme), до отрисовки его применяет public/boot.js:
   на <html> ставятся data-theme и data-theme-choice. */
export const THEMES = [
  { id: "system", label: "Как в системе", icon: Monitor },
  { id: "light", label: "Светлая", icon: Sun },
  { id: "dark", label: "Тёмная", icon: Moon },
] as const;
export type ThemeId = (typeof THEMES)[number]["id"];

const root = () => document.documentElement;
const readTheme = (): ThemeId => {
  const choice = root().getAttribute("data-theme-choice");
  return choice === "light" || choice === "dark" ? choice : "system";
};
const save = (value: string) => {
  try { localStorage.setItem("liga-theme", value); } catch { /* приватный режим: выбор действует до закрытия вкладки */ }
};

function applyTheme(choice: ThemeId) {
  const fn = (window as unknown as { __ligaTheme?: (c: string) => void }).__ligaTheme;
  if (fn) fn(choice);
  else { root().setAttribute("data-theme", choice === "dark" ? "dark" : "light"); root().setAttribute("data-theme-choice", choice); }
  save(choice);
}

export function useTheme() {
  const [theme, setTheme] = useState<ThemeId>(readTheme);
  return { theme, setTheme: (next: ThemeId) => { applyTheme(next); setTheme(next); } };
}

/* Кнопка темы в шапке: значок показывает текущую тему, список даёт выбрать другую. */
export function ThemeMenu({ className }: { className?: string }) {
  const { theme, setTheme } = useTheme();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  const Current = THEMES.find((t) => t.id === theme)?.icon ?? Monitor;
  return (
    <div ref={box} className={clsx("relative", className)}>
      <button type="button" aria-expanded={open} aria-controls="theme-panel" aria-label="Тема сайта" title="Тема сайта" onClick={() => setOpen((v) => !v)}
        className="flex size-9 items-center justify-center rounded-[var(--radius-control)] text-white/70 transition-colors hover:bg-white/10 hover:text-white pointer-coarse:size-11">
        <Current className="size-[18px]" aria-hidden="true" />
      </button>
      {open && (
        <div id="theme-panel" role="group" aria-label="Тема сайта"
          className="animate-rise absolute right-0 top-[calc(100%+6px)] z-50 w-52 rounded-[var(--radius-panel)] border border-line-strong bg-surface p-1.5">
          {THEMES.map(({ id, label, icon: Icon }) => (
            <button key={id} type="button" aria-pressed={theme === id} onClick={() => { setTheme(id); setOpen(false); }}
              className={clsx("flex min-h-10 w-full items-center gap-2.5 rounded-[var(--radius-control)] px-2.5 text-left text-[15px] transition-colors hover:bg-ice", theme === id ? "text-ink" : "text-muted")}>
              <Icon className="size-4" aria-hidden="true" />
              <span className="flex-1">{label}</span>
              {theme === id && <Check className="size-4 text-accent" aria-hidden="true" />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
