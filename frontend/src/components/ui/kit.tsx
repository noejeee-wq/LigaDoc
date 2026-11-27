import clsx from "clsx";
import { AlertCircle, AlertTriangle, CheckCircle2, ChevronDown, ChevronLeft, ChevronRight, Info, X } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Button } from "./Button";

/* ---------- сообщение на странице ---------- */
const TONES = {
  info: { box: "bg-ice text-ink", icon: Info, color: "text-brand-deep" },
  ok: { box: "bg-ok-soft text-ink", icon: CheckCircle2, color: "text-ok" },
  warn: { box: "bg-warn-soft text-ink", icon: AlertTriangle, color: "text-warn" },
  bad: { box: "bg-danger-soft text-ink", icon: AlertCircle, color: "text-danger" },
} as const;

export function Alert({ tone = "info", title, children, className, action }: { tone?: keyof typeof TONES; title?: ReactNode; children?: ReactNode; className?: string; action?: ReactNode }) {
  const { box, icon: Icon, color } = TONES[tone];
  return (
    <div className={clsx("flex items-start gap-3 rounded-[var(--radius-control)] px-4 py-3 text-base", box, className)} role={tone === "bad" ? "alert" : "status"}>
      <Icon className={clsx("mt-0.5 size-5 shrink-0", color)} aria-hidden="true" />
      <div className="min-w-0 flex-1">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className={clsx(title && "mt-0.5")}>{children}</div>}
        {action && <div className="mt-2.5">{action}</div>}
      </div>
    </div>
  );
}

/* ---------- статус: цвет всегда вместе со словом ---------- */
export function Badge({ tone = "neutral", children, className }: { tone?: "neutral" | "brand" | "ok" | "warn" | "bad"; children: ReactNode; className?: string }) {
  const styles = {
    neutral: "bg-ice text-ink-2", brand: "bg-ice text-brand-deep", ok: "bg-ok-soft text-ok", warn: "bg-warn-soft text-warn", bad: "bg-danger-soft text-danger",
  };
  return <span className={clsx("inline-flex w-fit items-center rounded-md px-2 py-0.5 text-sm font-semibold whitespace-nowrap", styles[tone], className)}>{children}</span>;
}

/* ---------- заготовка на время загрузки ---------- */
export function Skeleton({ className }: { className?: string }) {
  return <div className={clsx("skeleton rounded-md", className)} aria-hidden="true" />;
}

export function PageSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <div className="mx-auto w-full max-w-[1200px] px-4 py-10 sm:px-8" role="status" aria-label="Загружаем страницу">
      <Skeleton className="h-10 w-2/3 max-w-[480px]" />
      <Skeleton className="mt-4 h-5 w-full max-w-[620px]" />
      <div className="mt-10 flex flex-col gap-3">
        {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className="h-16 w-full" />)}
      </div>
    </div>
  );
}

/* ---------- ошибка загрузки страницы ---------- */
export function LoadError({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="mx-auto w-full max-w-[640px] px-4 py-16 sm:px-8">
      <Alert tone="bad" title="Страница не открылась" action={onRetry && <Button size="sm" variant="secondary" onClick={onRetry}>Повторить</Button>}>{message}</Alert>
    </div>
  );
}

/* ---------- хлебные крошки ---------- */
export function Crumbs({ items }: { items: { label: string; to?: string }[] }) {
  const parent = [...items].reverse().find((item) => item.to);
  return (
    <nav aria-label="Вы находитесь здесь" className="no-print mb-5 text-sm text-muted">
      {/* На телефоне вся цепочка заняла бы три строки: остаётся шаг назад. */}
      {parent?.to && <Link to={parent.to} className="inline-flex min-h-8 items-center gap-1 sm:hidden"><ChevronLeft className="size-4" aria-hidden="true" />{parent.label}</Link>}
      <div className="hidden flex-wrap items-center gap-x-1.5 gap-y-1 sm:flex">
      {items.map((item, i) => (
        <span key={item.label + i} className="flex min-w-0 items-center gap-1.5">
          {i > 0 && <ChevronRight className="size-3.5 shrink-0" aria-hidden="true" />}
          {item.to ? <Link to={item.to} className="transition-colors hover:text-ink hover:underline underline-offset-3">{item.label}</Link>
            : <span aria-current="page" className="line-clamp-1 text-ink">{item.label}</span>}
        </span>
      ))}
      </div>
    </nav>
  );
}

/* ---------- раскрывающийся блок ---------- */
export function Disclosure({ title, children, defaultOpen, className, name }: { title: ReactNode; children: ReactNode; defaultOpen?: boolean; className?: string; name?: string }) {
  /* name объединяет блоки в аккордеон: открыт один, как в блоке 21st.dev «FAQ 3». */
  return (
    <details open={defaultOpen} name={name} className={clsx("group border-b border-line", className)}>
      <summary className="flex min-h-14 items-center justify-between gap-4 rounded-sm py-4 text-base font-medium transition-colors group-open:font-semibold">
        <span>{title}</span>
        <ChevronDown className="chevron size-4 shrink-0 text-muted" aria-hidden="true" />
      </summary>
      <div className="animate-rise pb-5 text-[15px] leading-relaxed text-muted">{children}</div>
    </details>
  );
}

/* ---------- всплывающие сообщения ---------- */
type Toast = { id: number; text: string; tone: "info" | "bad"; action?: { label: string; run: () => void } };
type ToastFn = (text: string, options?: { tone?: Toast["tone"]; action?: Toast["action"] }) => void;
const ToastContext = createContext<ToastFn>(() => {});
export const useToast = () => useContext(ToastContext);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const next = useRef(1);
  const close = useCallback((id: number) => setItems((list) => list.filter((t) => t.id !== id)), []);
  const push = useCallback<ToastFn>((text, options) => {
    const id = next.current++;
    setItems((list) => [...list.slice(-2), { id, text, tone: options?.tone ?? "info", action: options?.action }]);
    /* Ошибка и сообщение с кнопкой остаются, пока их не закроют. */
    if (options?.tone !== "bad" && !options?.action) setTimeout(() => close(id), 5000);
  }, [close]);
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div className="no-print pointer-events-none fixed inset-x-4 bottom-[calc(16px+env(safe-area-inset-bottom))] z-50 flex flex-col items-center gap-2" aria-live="polite">
        {items.map((toast) => (
          <div key={toast.id} role={toast.tone === "bad" ? "alert" : "status"}
            className={clsx("animate-rise pointer-events-auto flex max-w-[480px] items-center gap-3 rounded-[var(--radius-control)] px-4 py-3 text-base shadow-float", toast.tone === "bad" ? "bg-danger text-on-danger" : "bg-brand text-on-brand")}>
            <span className="min-w-0">{toast.text}</span>
            {toast.action && (
              <button type="button" className="shrink-0 rounded font-semibold underline underline-offset-3" onClick={() => { toast.action?.run(); close(toast.id); }}>{toast.action.label}</button>
            )}
            {(toast.tone === "bad" || toast.action) && (
              <button type="button" aria-label="Закрыть сообщение" className="-mr-1 flex size-7 shrink-0 items-center justify-center rounded opacity-80 hover:opacity-100" onClick={() => close(toast.id)}><X className="size-4" aria-hidden="true" /></button>
            )}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

/* ---------- подтверждение необратимого действия ---------- */
export function ConfirmDialog({ open, title, children, confirm, onConfirm, onClose, loading }: {
  open: boolean; title: string; children?: ReactNode; confirm: string; onConfirm: () => void; onClose: () => void; loading?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);
  return (
    <dialog ref={ref} onClose={onClose} onClick={(e) => { if (e.target === ref.current) onClose(); }} aria-labelledby="confirm-title"
      className="m-auto w-[calc(100%-32px)] max-w-[440px] rounded-[var(--radius-panel)] bg-surface p-0 text-ink shadow-float backdrop:bg-backdrop">
      <div className="flex flex-col gap-3 p-6">
        <h2 id="confirm-title" className="text-xl leading-tight">{title}</h2>
        {children && <div className="text-base text-muted">{children}</div>}
        <div className="mt-2 flex flex-wrap gap-2">
          <Button variant="danger" onClick={onConfirm} loading={loading}>{confirm}</Button>
          <Button variant="secondary" onClick={onClose}>Отмена</Button>
        </div>
      </div>
    </dialog>
  );
}
