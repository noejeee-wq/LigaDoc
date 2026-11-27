import clsx from "clsx";
import { Loader2 } from "lucide-react";
import { forwardRef, useEffect, useState, type AnchorHTMLAttributes, type ButtonHTMLAttributes, type ReactNode } from "react";
import { Link } from "react-router-dom";

/* Кнопка в духе shadcn, как на сайтах ЛИГИ: монохром, скругление 8px, без теней. Нажатие утапливает,
   при загрузке подпись остаётся невидимой и держит ширину, поверх появляется спиннер. */
const base =
  "relative inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-[var(--radius-control)] border font-medium " +
  "outline-none select-none transition-[background-color,border-color,color,opacity,transform] duration-150 " +
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent active:translate-y-px " +
  "aria-disabled:opacity-50 disabled:opacity-50 disabled:active:translate-y-0 [&_svg]:pointer-events-none [&_svg]:shrink-0";

const variants = {
  primary: "border-accent bg-accent text-on-accent hover:opacity-90",
  secondary: "border-line-strong bg-surface text-ink hover:border-line-hover hover:bg-ice active:bg-ice-strong",
  soft: "border-transparent bg-ice text-ink hover:bg-ice-strong",
  ghost: "border-transparent bg-transparent text-ink hover:bg-ice active:bg-ice-strong",
  danger: "border-danger bg-danger text-on-danger hover:opacity-90",
  "danger-outline": "border-line-strong bg-surface text-danger hover:border-danger hover:bg-danger-soft",
  link: "border-transparent bg-transparent !px-0 text-ink underline decoration-[color-mix(in_srgb,currentColor_35%,transparent)] underline-offset-[3px] hover:decoration-current",
} as const;

/* На сенсорном экране цель нажатия не меньше 44px. */
const sizes = {
  sm: "min-h-9 px-3 text-sm [&_svg]:size-4 pointer-coarse:min-h-11",
  md: "min-h-11 px-5 text-[15px] [&_svg]:size-[18px]",
  lg: "min-h-13 px-6 text-base [&_svg]:size-5",
  icon: "size-9 text-sm [&_svg]:size-[18px] pointer-coarse:size-11",
} as const;

type Style = { variant?: keyof typeof variants; size?: keyof typeof sizes; block?: boolean; className?: string };

export const buttonClass = ({ variant = "primary", size = "md", block, className }: Style) =>
  clsx(base, variants[variant], sizes[size], block && "w-full", className);

type ButtonProps = Style & ButtonHTMLAttributes<HTMLButtonElement> & { loading?: boolean; loadingLabel?: string };

/* Спиннер появляется через 200ms: быстрый ответ обходится без мигания. */
function useDelayed(active: boolean, delay = 200) {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (!active) { setShown(false); return; }
    const timer = setTimeout(() => setShown(true), delay);
    return () => clearTimeout(timer);
  }, [active, delay]);
  return shown;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant, size, block, className, loading = false, loadingLabel, children, type = "button", disabled, ...props }, ref,
) {
  const spinning = useDelayed(loading);
  return (
    <button ref={ref} type={type} disabled={disabled || loading} aria-busy={loading || undefined}
      className={buttonClass({ variant, size, block, className })} {...props}>
      <span className={clsx("inline-flex items-center justify-center gap-2", spinning && "invisible")}>{children}</span>
      {spinning && (
        <span className="absolute inset-0 flex items-center justify-center gap-2 overflow-hidden px-2">
          <Loader2 className="animate-spin" aria-hidden="true" />
          {loadingLabel && <span className="truncate">{loadingLabel}</span>}
        </span>
      )}
    </button>
  );
});

type LinkProps = Style & { to: string; children: ReactNode; external?: boolean } & Omit<AnchorHTMLAttributes<HTMLAnchorElement>, "href">;

export function ButtonLink({ variant, size, block, className, to, children, external, ...props }: LinkProps) {
  const classes = buttonClass({ variant, size, block, className });
  if (external) return <a href={to} className={classes} {...props}>{children}</a>;
  return <Link to={to} className={classes} {...props}>{children}</Link>;
}
