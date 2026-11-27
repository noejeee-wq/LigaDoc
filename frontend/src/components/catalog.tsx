import clsx from "clsx";
import {
  BadgePercent, BriefcaseBusiness, Building2, FileText, CarFront, ChevronRight, ClipboardPenLine, FilePenLine, FileWarning, Handshake, Landmark, LayoutGrid,
  MessageSquareWarning, Package, ReceiptText, Scale, ScrollText, Search, ShieldCheck, Star, Store, UsersRound, type LucideIcon,
} from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "@/lib/api";
import { rub } from "@/lib/format";
import type { DocCard, PackageOffer } from "@/lib/types";
import { Button } from "./ui/Button";

export const CATEGORY_ICONS: Record<string, LucideIcon> = {
  "": LayoutGrid, popular: Star, packages: Package, pretenzii: FileWarning, "v-sud": Scale, zhaloby: MessageSquareWarning,
  zayavleniya: ClipboardPenLine, rabota: BriefcaseBusiness, dogovory: FilePenLine, raspiski: ReceiptText, doverennosti: ShieldCheck,
  soglasheniya: Handshake, semya: UsersRound, nasledstvo: ScrollText, nedvizhimost: Building2, avto: CarFront, gosorgany: Landmark, biznes: Store,
};

/* Строка каталога по блоку 21st.dev «Item With Actions»: значок раздела, название и описание, цена справа.
   Нажимается целиком. */
export function DocRow({ doc }: { doc: DocCard }) {
  const Icon = CATEGORY_ICONS[doc.category] ?? FileText;
  return (
    <li>
      <Link to={`/dokumenty/${doc.slug}`} className="group flex items-center gap-4 rounded-[var(--radius-panel)] border border-line bg-surface p-3.5 transition-colors hover:border-line-hover sm:p-4">
        <span className="hidden size-10 shrink-0 items-center justify-center rounded-md bg-ice text-ink-2 transition-colors group-hover:bg-accent group-hover:text-on-accent sm:flex">
          <Icon className="size-[18px]" aria-hidden="true" />
        </span>
        <span className="min-w-0 flex-1">
          <b className="block leading-snug font-medium text-ink">{doc.title}</b>
          {doc.summary && <span className="mt-0.5 line-clamp-2 block text-sm text-muted sm:line-clamp-1">{doc.summary}</span>}
        </span>
        <span className="shrink-0 text-right font-semibold tabular-nums">{rub(doc.price)}</span>
        <ChevronRight className="hidden size-[18px] shrink-0 text-faint transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-ink sm:block" aria-hidden="true" />
      </Link>
    </li>
  );
}

/* Прейскурант пакетов: ситуация, состав, цена и экономия читаются сверху вниз. */
export function PackageItem({ offer, compact }: { offer: PackageOffer; compact?: boolean }) {
  return (
    <Link to={`/dokumenty/${offer.slug}`} className={clsx("group flex h-full flex-col gap-2 rounded-[var(--radius-panel)] border border-line bg-surface p-5 transition-colors duration-150 hover:border-line-hover", compact && "justify-between")}>
      <span className="flex items-start justify-between gap-3">
        <span className="flex min-w-0 items-center gap-3">
          <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-ice transition-colors group-hover:bg-accent group-hover:text-on-accent"><Package className="size-4" aria-hidden="true" /></span>
          <b className="text-[17px] leading-snug font-semibold tracking-tight">{offer.label}</b>
        </span>
        <span className="shrink-0 text-[17px] font-semibold tabular-nums">{rub(offer.price)}</span>
      </span>
      <span className="text-sm text-muted">{offer.summary}</span>
      {offer.saving > 0 && <span className="mt-auto inline-flex w-fit items-center gap-1.5 pt-2 text-sm font-medium text-ok"><BadgePercent className="size-4" aria-hidden="true" />Выгоднее на {rub(offer.saving)}, чем по отдельности</span>}
    </Link>
  );
}

/* Поиск с подсказками: список документов появляется по ходу ввода, Enter ведёт в каталог. */
export function SearchBox({ initial = "", size = "lg", autoFocus }: { initial?: string; size?: "lg" | "md"; autoFocus?: boolean }) {
  const navigate = useNavigate();
  const [value, setValue] = useState(initial);
  const [items, setItems] = useState<DocCard[]>([]);
  const [state, setState] = useState<"idle" | "loading" | "done">("idle");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const box = useRef<HTMLFormElement>(null);
  const listId = useId();
  const q = value.trim();

  useEffect(() => {
    if (q.length < 2) { setItems([]); setState("idle"); return; }
    setState("loading");
    const timer = setTimeout(() => {
      api<{ documents: DocCard[] }>("docs/search?" + new URLSearchParams({ q, kind: "client" }))
        .then((r) => { setItems(r.documents.slice(0, 6)); setState("done"); setActive(-1); })
        .catch(() => setState("idle"));
    }, 220);
    return () => clearTimeout(timer);
  }, [q]);

  useEffect(() => {
    const away = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, []);

  const goCatalog = () => navigate(q ? `/dokumenty?${new URLSearchParams({ q })}` : "/dokumenty");
  const showList = open && q.length >= 2 && state !== "idle";

  return (
    <form ref={box} role="search" className="relative" onSubmit={(e) => {
      e.preventDefault();
      if (active >= 0 && items[active]) navigate(`/dokumenty/${items[active].slug}`);
      else goCatalog();
    }}>
      <label htmlFor={listId + "-q"} className="sr-only">Опишите ситуацию</label>
      <div className={clsx("flex items-center gap-2 rounded-[var(--radius-panel)] border border-line-strong bg-surface pl-4 transition-[border-color,box-shadow] focus-within:border-brand focus-within:ring-3 focus-within:ring-brand/10", size === "lg" ? "p-1.5" : "p-1")}>
        <Search className="size-5 shrink-0 text-muted" aria-hidden="true" />
        <input id={listId + "-q"} type="search" name="q" value={value} autoFocus={autoFocus} autoComplete="off" maxLength={200} placeholder="Опишите ситуацию"
          role="combobox" aria-expanded={showList} aria-controls={listId} aria-autocomplete="list" aria-activedescendant={active >= 0 ? `${listId}-${active}` : undefined}
          onChange={(e) => { setValue(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)}
          onKeyDown={(e) => {
            if (e.key === "Escape") setOpen(false);
            if (!showList || !items.length) return;
            if (e.key === "ArrowDown") { e.preventDefault(); setActive((i) => (i + 1) % items.length); }
            if (e.key === "ArrowUp") { e.preventDefault(); setActive((i) => (i <= 0 ? items.length - 1 : i - 1)); }
          }}
          className="min-w-0 flex-1 appearance-none border-0 bg-transparent py-2 text-base outline-none placeholder:text-faint [&::-webkit-search-cancel-button]:appearance-none" />
        <Button type="submit" size={size === "lg" ? "md" : "sm"} className="max-sm:px-3">
          <span className="sm:hidden">Найти</span><span className="max-sm:hidden">Найти документы</span>
        </Button>
      </div>
      {showList && (
        <div id={listId} role="listbox" aria-label="Подходящие документы" className="animate-rise absolute inset-x-0 top-[calc(100%+6px)] z-20 overflow-hidden rounded-[var(--radius-panel)] border border-line bg-surface p-1.5 text-left shadow-float">
          {state === "loading" && !items.length && <p className="px-3 py-2.5 text-base text-muted">Ищем документы…</p>}
          {state === "done" && !items.length && (
            <div className="px-3 py-2.5 text-base">
              <p>Готового документа по запросу нет.</p>
              <Link className="text-link" to={`/dokumenty/ii?${new URLSearchParams({ t: q })}`}>Составить с нейросетью</Link>
            </div>
          )}
          {items.map((doc, i) => (
            <Link key={doc.slug} id={`${listId}-${i}`} role="option" aria-selected={active === i} to={`/dokumenty/${doc.slug}`}
              className={clsx("flex items-baseline justify-between gap-4 rounded-lg px-3 py-2 transition-colors hover:bg-ice", active === i && "bg-ice")}>
              <span className="min-w-0 text-base font-medium leading-snug">{doc.title}</span>
              <span className="shrink-0 text-sm text-muted tabular-nums">{rub(doc.price)}</span>
            </Link>
          ))}
          {items.length > 0 && (
            <button type="submit" className="mt-1 w-full rounded-lg px-3 py-2 text-left text-sm font-medium text-ink transition-colors hover:bg-ice">Все результаты в каталоге</button>
          )}
        </div>
      )}
    </form>
  );
}
