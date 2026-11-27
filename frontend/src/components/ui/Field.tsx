import clsx from "clsx";
import { AlertCircle, Check, ChevronDown, Eye, EyeOff, X } from "lucide-react";
import { forwardRef, useEffect, useMemo, useRef, useState, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";

export const controlClass =
  "w-full min-h-11 rounded-[var(--radius-control)] border border-line-strong bg-surface px-3 py-2 text-base text-ink shadow-control " +
  "placeholder:text-faint transition-[border-color,box-shadow] duration-150 hover:border-line-hover " +
  "focus:border-brand focus:outline-none focus:ring-3 focus:ring-brand/15 " +
  "aria-invalid:border-danger aria-invalid:focus:ring-danger/15 disabled:bg-page disabled:text-muted";

type WrapProps = {
  id: string;
  label?: ReactNode;
  required?: boolean;
  hint?: ReactNode;
  error?: string;
  children: ReactNode;
  className?: string;
};

/* Подпись над полем. Ошибка встаёт на место подсказки: новая строка не появляется. */
export function FieldWrap({ id, label, required, hint, error, children, className }: WrapProps) {
  return (
    <div className={clsx("flex flex-col gap-1.5", className)}>
      {label && (
        <label htmlFor={id} className="text-base font-semibold leading-snug">
          {label}
          {required && <span className="ml-0.5 text-danger" aria-hidden="true">*</span>}
        </label>
      )}
      {children}
      {error ? (
        <p id={`${id}-note`} className="flex items-start gap-1.5 text-sm text-danger" role="alert">
          <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />{error}
        </p>
      ) : hint ? (
        <p id={`${id}-note`} className="text-sm text-muted">{hint}</p>
      ) : null}
    </div>
  );
}

const described = (id: string, hint?: ReactNode, error?: string) => (hint || error ? `${id}-note` : undefined);

type TextProps = Omit<WrapProps, "children"> & Omit<InputHTMLAttributes<HTMLInputElement>, "id" | "className"> & { inputClass?: string; suffix?: ReactNode };

export const TextField = forwardRef<HTMLInputElement, TextProps>(function TextField(
  { id, label, required, hint, error, className, inputClass, suffix, ...props }, ref,
) {
  return (
    <FieldWrap id={id} label={label} required={required} hint={hint} error={error} className={className}>
      <div className="relative">
        <input ref={ref} id={id} aria-required={required || undefined} aria-invalid={error ? true : undefined} aria-describedby={described(id, hint, error)}
          className={clsx(controlClass, suffix && "pr-9", inputClass)} {...props} />
        {suffix && <span className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-muted">{suffix}</span>}
      </div>
    </FieldWrap>
  );
});

type AreaProps = Omit<WrapProps, "children"> & Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "id" | "className"> & { inputClass?: string };

export const TextArea = forwardRef<HTMLTextAreaElement, AreaProps>(function TextArea(
  { id, label, required, hint, error, className, inputClass, ...props }, ref,
) {
  return (
    <FieldWrap id={id} label={label} required={required} hint={hint} error={error} className={className}>
      <textarea ref={ref} id={id} aria-required={required || undefined} aria-invalid={error ? true : undefined} aria-describedby={described(id, hint, error)}
        className={clsx(controlClass, "resize-y leading-relaxed", inputClass)} {...props} />
    </FieldWrap>
  );
});

type SelectProps = Omit<WrapProps, "children"> & Omit<SelectHTMLAttributes<HTMLSelectElement>, "id" | "className"> & { options: { value: string; label: string }[] };

export function SelectField({ id, label, required, hint, error, className, options, ...props }: SelectProps) {
  return (
    <FieldWrap id={id} label={label} required={required} hint={hint} error={error} className={className}>
      <div className="relative">
        <select id={id} aria-invalid={error ? true : undefined} aria-describedby={described(id, hint, error)}
          className={clsx(controlClass, "appearance-none pr-9")} {...props}>
          {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
        <ChevronDown className="pointer-events-none absolute right-3 top-1/2 size-4 -translate-y-1/2 text-muted" aria-hidden="true" />
      </div>
    </FieldWrap>
  );
}

type CheckProps = { id: string; label: ReactNode; hint?: ReactNode; error?: string; className?: string } & Omit<InputHTMLAttributes<HTMLInputElement>, "id" | "className" | "type">;

export function CheckField({ id, label, hint, error, className, ...props }: CheckProps) {
  return (
    <div className={clsx("flex flex-col gap-1.5", className)}>
      <label htmlFor={id} className="group flex cursor-pointer items-start gap-3 text-base leading-snug">
        <span className="relative mt-px flex size-5 shrink-0 items-center justify-center">
          <input id={id} type="checkbox" aria-invalid={error ? true : undefined} aria-describedby={described(id, hint, error)}
            className="peer size-5 cursor-pointer appearance-none rounded-md border border-line-strong bg-surface shadow-control transition-colors checked:border-accent checked:bg-accent hover:border-line-hover checked:hover:opacity-90 aria-invalid:border-danger focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            {...props} />
          <Check className="pointer-events-none absolute size-3.5 stroke-[3] text-on-accent opacity-0 peer-checked:opacity-100" aria-hidden="true" />
        </span>
        <span>{label}</span>
      </label>
      {error ? (
        <p id={`${id}-note`} className="flex items-start gap-1.5 pl-8 text-sm text-danger" role="alert">
          <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />{error}
        </p>
      ) : hint ? <p id={`${id}-note`} className="pl-8 text-sm text-muted">{hint}</p> : null}
    </div>
  );
}

const normalize = (text: string) => text.toLowerCase().replace(/ё/g, "е");

type ComboProps = Omit<WrapProps, "children"> & {
  value: string;
  options: string[];
  onChange: (value: string) => void;
  maxLength?: number;
  emptyText?: string;
};

/* Поле с подсказками, в которое можно и выбрать, и вписать своё. Системный datalist фильтруется по значению
   в поле и после выбора показывает только его, поэтому при открытии здесь виден весь список, а сужает его только ввод. */
export function ComboField({ id, label, required, hint, error, className, value, options, onChange, maxLength, emptyText }: ComboProps) {
  const [open, setOpen] = useState(false);
  const [typing, setTyping] = useState(false);
  const [active, setActive] = useState(-1);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);

  const shown = useMemo(() => {
    const words = normalize(value).split(/\s+/).filter(Boolean);
    if (!typing || !words.length) return options;
    return options.filter((option) => { const text = normalize(option); return words.every((word) => text.includes(word)); });
  }, [options, value, typing]);

  useEffect(() => {
    if (open) list.current?.children[active]?.scrollIntoView({ block: "nearest" });
  }, [open, active]);

  const show = () => {
    if (open) return;
    setTyping(false);
    setActive(options.indexOf(value));
    setOpen(true);
  };
  const choose = (option: string) => {
    onChange(option);
    setTyping(false);
    setOpen(false);
    input.current?.focus();
  };

  return (
    <FieldWrap id={id} label={label} required={required} hint={hint} error={error} className={className}>
      <div className="relative">
        <input ref={input} id={id} type="text" role="combobox" autoComplete="off" maxLength={maxLength} value={value}
          aria-expanded={open} aria-controls={`${id}-list`} aria-autocomplete="list" aria-required={required || undefined}
          aria-activedescendant={open && active >= 0 && shown[active] ? `${id}-${active}` : undefined}
          aria-invalid={error ? true : undefined} aria-describedby={described(id, hint, error)}
          className={clsx(controlClass, value ? "pr-20" : "pr-11")}
          onClick={show} onBlur={() => setOpen(false)}
          onChange={(e) => { onChange(e.target.value); setTyping(true); setActive(-1); setOpen(true); }}
          onKeyDown={(e) => {
            if (e.key === "Escape" && open) { e.preventDefault(); setOpen(false); return; }
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              e.preventDefault();
              if (!open) { show(); return; }
              if (!shown.length) return;
              const step = e.key === "ArrowDown" ? 1 : -1;
              setActive((i) => (i < 0 ? (step > 0 ? 0 : shown.length - 1) : (i + step + shown.length) % shown.length));
              return;
            }
            if (e.key === "Enter" && open && active >= 0 && shown[active]) { e.preventDefault(); choose(shown[active]); }
          }} />
        <div className="absolute inset-y-0 right-0 flex items-center">
          {value && (
            <button type="button" aria-label="Очистить поле" onMouseDown={(e) => e.preventDefault()}
              onClick={() => { onChange(""); setTyping(false); setActive(-1); setOpen(true); input.current?.focus(); }}
              className="flex size-10 items-center justify-center rounded-lg text-muted transition-colors hover:text-ink">
              <X className="size-[18px]" aria-hidden="true" />
            </button>
          )}
          <button type="button" tabIndex={-1} aria-label={open ? "Свернуть список" : "Показать весь список"} onMouseDown={(e) => e.preventDefault()}
            onClick={() => { if (open) setOpen(false); else { show(); input.current?.focus(); } }}
            className="flex size-10 items-center justify-center rounded-lg text-muted transition-colors hover:text-ink">
            <ChevronDown className={clsx("size-[18px]", open && "rotate-180")} aria-hidden="true" />
          </button>
        </div>
        {open && (
          <ul ref={list} id={`${id}-list`} role="listbox" aria-label="Подходящие варианты" onMouseDown={(e) => e.preventDefault()}
            className="absolute inset-x-0 top-[calc(100%+6px)] z-20 max-h-72 overflow-y-auto overscroll-contain rounded-[var(--radius-control)] border border-line bg-surface p-1.5 shadow-float">
            {shown.map((option, i) => (
              <li key={option} id={`${id}-${i}`} role="option" aria-selected={option === value} onClick={() => choose(option)} onMouseMove={() => { if (active !== i) setActive(i); }}
                className={clsx("flex cursor-pointer items-start justify-between gap-3 rounded-lg px-3 py-2 text-base leading-snug", active === i && "bg-ice", option === value && "font-semibold")}>
                <span className="min-w-0">{option}</span>
                {option === value && <Check className="mt-1 size-4 shrink-0 text-brand-deep" aria-hidden="true" />}
              </li>
            ))}
            {shown.length === 0 && <li role="presentation" className="px-3 py-2 text-sm text-muted">{emptyText ?? "Ничего не нашлось."}</li>}
          </ul>
        )}
      </div>
    </FieldWrap>
  );
}

export function PasswordField({ id, label, hint, error, required, className, ...props }: Omit<TextProps, "type" | "suffix" | "inputClass">) {
  const [shown, setShown] = useState(false);
  return (
    <FieldWrap id={id} label={label} required={required} hint={hint} error={error} className={className}>
      <div className="relative">
        <input id={id} type={shown ? "text" : "password"} maxLength={128} aria-invalid={error ? true : undefined} aria-describedby={described(id, hint, error)}
          className={clsx(controlClass, "pr-12")} {...props} />
        <button type="button" onClick={() => setShown((v) => !v)} aria-label={shown ? "Скрыть пароль" : "Показать пароль"} aria-pressed={shown}
          className="absolute inset-y-0 right-0 flex w-11 items-center justify-center rounded-r-[var(--radius-control)] text-muted transition-colors hover:text-ink focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent">
          {shown ? <EyeOff className="size-[18px]" aria-hidden="true" /> : <Eye className="size-[18px]" aria-hidden="true" />}
        </button>
      </div>
    </FieldWrap>
  );
}
