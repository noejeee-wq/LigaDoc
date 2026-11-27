import clsx from "clsx";
import { Check, Search, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CATEGORY_ICONS, DocRow, PackageItem } from "@/components/catalog";
import { useHelper } from "@/components/Helper";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Alert, LoadError, PageSkeleton, Skeleton } from "@/components/ui/kit";
import { api } from "@/lib/api";
import { latestDrafts, removeDraft } from "@/lib/drafts";
import { countDocs, plural } from "@/lib/format";
import { usePage, useTitle } from "@/lib/page";
import type { CatalogData, DocCard } from "@/lib/types";

const GROUP_LIMIT = 5;
const SPECIAL: Record<string, string> = { "": "Все документы", popular: "Популярные", packages: "Пакеты" };

function DraftBanner() {
  const [draft, setDraft] = useState<ReturnType<typeof latestDrafts>[number] | null>(() => latestDrafts()[0] ?? null);
  if (!draft) return null;
  return (
    <div className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-[var(--radius-panel)] border border-line bg-side px-4 py-3">
      <div className="min-w-0 flex-1 basis-60">
        <p className="text-sm text-muted">Анкета не закончена</p>
        <p className="font-semibold leading-snug">{draft.title}</p>
      </div>
      <ButtonLink to={`/dokumenty/${draft.slug}/anketa`} size="sm">Продолжить</ButtonLink>
      <Button size="sm" variant="ghost" onClick={() => { removeDraft(draft.slug); setDraft(null); }}>Удалить ответы</Button>
    </div>
  );
}

/* Боковая панель: светло-серая плоская плашка, шапка «Разделы» со сбросом, строки с отметкой и счётчиком.
   На телефоне это лента чипов над списком. */
function CategoryNav({ items, current, onChoose }: { items: { id: string; name: string; count: number }[]; current: string; onChoose: (id: string) => void }) {
  return (
    <nav aria-label="Разделы каталога" className="lg:rounded-[var(--radius-panel)] lg:bg-side lg:p-3">
      <div className="mb-2 hidden items-center justify-between px-2 pt-1 pb-2 lg:flex">
        <span className="text-sm font-medium">Разделы</span>
        <Link to="/dokumenty" onClick={() => onChoose("")} className={clsx("text-xs transition-colors", current ? "text-ink hover:underline" : "pointer-events-none text-faint")}>Сбросить</Link>
      </div>
      <ul className="no-scrollbar -mx-4 flex gap-1.5 overflow-x-auto px-4 pb-1 lg:mx-0 lg:flex-col lg:gap-0 lg:overflow-visible lg:p-0">
        {items.map((item) => {
          const Icon = CATEGORY_ICONS[item.id] ?? CATEGORY_ICONS[""];
          const active = item.id === current;
          return (
            <li key={item.id} className="shrink-0">
              <Link to={item.id ? `/dokumenty?cat=${item.id}` : "/dokumenty"} aria-current={active ? "page" : undefined} onClick={() => onChoose(item.id)}
                className={clsx("group flex min-h-10 items-center gap-2.5 rounded-full border px-3.5 text-sm transition-colors pointer-coarse:min-h-11 lg:min-h-9 lg:rounded-[var(--radius-control)] lg:border-transparent lg:px-2",
                  active ? "border-brand bg-brand text-on-brand lg:bg-ice-strong lg:text-ink" : "border-line-strong bg-surface text-ink hover:bg-ice lg:bg-transparent lg:hover:bg-ice-strong")}>
                <span aria-hidden="true" className={clsx("hidden size-4 shrink-0 items-center justify-center rounded-[4px] border lg:flex", active ? "border-brand bg-brand text-on-brand" : "border-line-strong")}>
                  {active && <Check className="size-3 stroke-[3]" />}
                </span>
                <Icon className={clsx("size-4 shrink-0 lg:hidden", active ? "text-on-brand" : "text-muted")} aria-hidden="true" />
                <span className={clsx("whitespace-nowrap lg:min-w-0 lg:flex-1 lg:whitespace-normal lg:leading-snug", active && "lg:font-medium")}>{item.name}</span>
                <span className={clsx("text-xs tabular-nums", active ? "text-on-brand/80 lg:text-muted" : "text-faint")}>{item.count}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

export function Catalog() {
  const { payload, error, reload } = usePage<CatalogData>("/dokumenty", true);
  const [params, setParams] = useSearchParams();
  const helper = useHelper();
  const cat = params.get("cat") ?? "";
  const urlQuery = params.get("q") ?? "";
  const [value, setValue] = useState(urlQuery);
  const [found, setFound] = useState<{ q: string; docs: DocCard[] } | null>(null);
  const [searchError, setSearchError] = useState(false);
  const [showAllPackages, setShowAllPackages] = useState(false);
  const [retry, setRetry] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const q = value.trim();

  useEffect(() => { setValue(urlQuery); }, [urlQuery]);

  useEffect(() => {
    if (!q) { setFound(null); setSearchError(false); return; }
    const timer = setTimeout(() => {
      api<{ documents: DocCard[] }>("docs/search?" + new URLSearchParams({ q, kind: "client" }))
        .then((r) => { setFound({ q, docs: r.documents }); setSearchError(false); })
        .catch(() => setSearchError(true));
      setParams((prev) => { const next = new URLSearchParams(prev); next.set("q", q); next.delete("cat"); return next; }, { replace: true });
    }, 250);
    return () => clearTimeout(timer);
  }, [q, retry, setParams]);

  const clear = () => {
    setValue("");
    setParams((prev) => { const next = new URLSearchParams(prev); next.delete("q"); return next; }, { replace: true });
    input.current?.focus();
  };

  const data = payload?.data;
  const nav = useMemo(() => {
    if (!data) return [];
    return [
      { id: "", name: "Все", count: data.documents.length },
      { id: "packages", name: "Пакеты", count: data.packages.length },
      { id: "popular", name: "Популярные", count: data.popular_count },
      ...data.categories.filter((c) => c.count > 0),
    ];
  }, [data]);

  const categoryName = cat ? (SPECIAL[cat] ?? data?.categories.find((c) => c.id === cat)?.name ?? "Документы") : "Каталог документов";
  useTitle(q ? `${q}: документы` : categoryName);

  if (error) return <LoadError message={error.message} onRetry={reload} />;
  if (!data) return <PageSkeleton rows={7} />;

  const searching = !!q;
  const stale = searching && found?.q !== q;
  const shown = searching ? found?.docs ?? [] : cat === "popular" ? data.documents.filter((d) => d.popular)
    : cat && cat !== "packages" ? data.documents.filter((d) => d.category === cat) : [];
  const docsOnly = data.documents.filter((d) => !d.slug.startsWith("paket-"));

  return (
    <div className="mx-auto w-full max-w-[1200px] px-4 pt-8 pb-16 sm:px-8 sm:pt-10">
      <h1 className="mt-2 text-[32px] leading-tight sm:text-[40px]">{categoryName}</h1>

      {/* Поиск держится под шапкой, чтобы не возвращаться наверх при длинном списке. */}
      <form role="search" className="sticky top-0 z-20 -mx-4 mt-4 md:top-16 bg-page/90 px-4 py-2 backdrop-blur-sm sm:mx-0 sm:max-w-[640px] sm:px-0" onSubmit={(e) => { e.preventDefault(); input.current?.blur(); }}>
        <label htmlFor="catalog-q" className="sr-only">Опишите ситуацию</label>
        <div className="relative">
          <Search className="pointer-events-none absolute left-3.5 top-1/2 size-5 -translate-y-1/2 text-muted" aria-hidden="true" />
          <input ref={input} id="catalog-q" type="search" value={value} maxLength={200} autoComplete="off" placeholder="Опишите ситуацию" onChange={(e) => setValue(e.target.value)}
            className="min-h-12 w-full appearance-none rounded-[var(--radius-panel)] border border-line-strong bg-surface pr-11 pl-11 text-base transition-[border-color,box-shadow] placeholder:text-faint focus:border-brand focus:outline-none focus:ring-3 focus:ring-brand/10 [&::-webkit-search-cancel-button]:appearance-none" />
          {value && (
            <button type="button" aria-label="Очистить поиск" onClick={clear} className="absolute right-1 top-1/2 flex size-10 -translate-y-1/2 items-center justify-center rounded-lg text-muted transition-colors hover:bg-ice hover:text-ink"><X className="size-[18px]" aria-hidden="true" /></button>
          )}
        </div>
      </form>

      <DraftBanner />

      <div className="mt-6 grid gap-6 lg:grid-cols-[250px_minmax(0,1fr)] lg:gap-12">
        <aside className="min-w-0 lg:sticky lg:top-[88px] lg:max-h-[calc(100dvh-104px)] lg:self-start lg:overflow-y-auto lg:[scrollbar-width:thin]">
          <CategoryNav items={nav} current={searching ? "\u0000" : cat} onChoose={() => { setValue(""); setShowAllPackages(false); }} />
        </aside>

        <div className="min-w-0" aria-live="polite">
          {searching ? (
            <section aria-label="Результаты поиска">
              <p className="mb-2 text-sm text-muted">
                {stale ? "Ищем документы…" : searching && found ? `${found.docs.length ? `Нашли ${countDocs(found.docs.length)} по запросу` : "Ничего не нашли по запросу"} «${found.q}»` : ""}
              </p>
              {searchError && <Alert tone="bad" title="Поиск не сработал" action={<Button size="sm" variant="secondary" onClick={() => setRetry((n) => n + 1)}>Повторить</Button>}>Проверьте интернет и попробуйте ещё раз.</Alert>}
              {!found && !searchError && <div className="flex flex-col gap-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-16" />)}</div>}
              {found && found.docs.length > 0 && (
                <ul className={clsx("flex flex-col gap-2 transition-opacity duration-150", stale && "opacity-50")}>{found.docs.map((doc) => <DocRow key={doc.slug} doc={doc} />)}</ul>
              )}
              {found && !found.docs.length && !stale && (
                <div className="rounded-[var(--radius-panel)] border border-line bg-surface p-5">
                  <h2 className="text-xl leading-tight">Готового документа под это описание нет</h2>
                  <p className="mt-1.5 text-muted">Нейросеть составит черновик по вашему описанию, а помощник подскажет близкий документ из каталога. Можно попробовать другие слова, например «не отдают долг по расписке».</p>
                  <div className="mt-4 flex flex-wrap gap-2">
                    <ButtonLink to={`/dokumenty/ii?${new URLSearchParams({ t: q })}`}>Составить с нейросетью</ButtonLink>
                    <Button variant="secondary" onClick={() => helper.open(q)}>Спросить помощника</Button>
                    <Button variant="ghost" onClick={clear}>Очистить поиск</Button>
                  </div>
                </div>
              )}
            </section>
          ) : cat === "packages" ? (
            <section aria-label="Пакеты">
              <p className="mb-4 max-w-[620px] text-muted">Одна анкета, два документа в одном файле Word. Общие данные вводятся один раз.</p>
              <div className="grid gap-3 sm:grid-cols-2">{data.packages.map((offer) => <PackageItem key={offer.slug} offer={offer} />)}</div>
            </section>
          ) : cat ? (
            shown.length ? <ul className="flex flex-col gap-2">{shown.map((doc) => <DocRow key={doc.slug} doc={doc} />)}</ul> : (
              <div className="rounded-[var(--radius-panel)] border border-line bg-surface p-5">
                <p className="font-semibold">В этом разделе пока нет документов</p>
                <ButtonLink to="/dokumenty" variant="secondary" size="sm" className="mt-3">Показать все документы</ButtonLink>
              </div>
            )
          ) : (
            <>
              <section aria-labelledby="packages-h">
                <div className="flex items-baseline justify-between gap-4">
                  <h2 id="packages-h" className="text-xl leading-tight">Готовые пакеты</h2>
                  {data.packages.length > 3 && (
                    <Button variant="link" size="sm" aria-expanded={showAllPackages} onClick={() => setShowAllPackages((v) => !v)}>
                      {showAllPackages ? "Свернуть" : `Показать все ${data.packages.length}`}
                    </Button>
                  )}
                </div>
                <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  {(showAllPackages ? data.packages : data.packages.slice(0, 3)).map((offer) => <PackageItem key={offer.slug} offer={offer} />)}
                </div>
              </section>
              <section aria-labelledby="popular-h" className="mt-10">
                <h2 id="popular-h" className="text-xl leading-tight">Популярные документы</h2>
                <ul className="mt-3 flex flex-col gap-2">{docsOnly.filter((d) => d.popular).slice(0, GROUP_LIMIT).map((doc) => <DocRow key={doc.slug} doc={doc} />)}</ul>
                {data.popular_count > GROUP_LIMIT && <Link to="/dokumenty?cat=popular" className="text-link mt-3 inline-block text-base font-medium">Все популярные</Link>}
              </section>
              {data.categories.filter((c) => c.count > 0).map((category) => {
                const part = docsOnly.filter((d) => d.category === category.id);
                if (!part.length) return null;
                const rest = part.length - GROUP_LIMIT;
                return (
                  <section key={category.id} aria-labelledby={`g-${category.id}`} className="mt-10">
                    <h2 id={`g-${category.id}`} className="text-xl leading-tight">{category.name}</h2>
                    <ul className="mt-3 flex flex-col gap-2">{part.slice(0, GROUP_LIMIT).map((doc) => <DocRow key={doc.slug} doc={doc} />)}</ul>
                    {rest > 0 && <Link to={`/dokumenty?cat=${category.id}`} className="text-link mt-3 inline-block text-base font-medium">Ещё {rest}&nbsp;{plural(rest, "документ", "документа", "документов")}: {category.name.toLowerCase()}</Link>}
                  </section>
                );
              })}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
