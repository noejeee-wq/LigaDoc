import clsx from "clsx";
import { ExternalLink, Search } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Link, NavLink, useNavigate, useParams } from "react-router-dom";
import { Button, ButtonLink } from "@/components/ui/Button";
import { CheckField, PasswordField, SelectField, TextArea, TextField, controlClass } from "@/components/ui/Field";
import { Alert, Badge, ConfirmDialog, Crumbs, Disclosure, PageSkeleton, Skeleton, useToast } from "@/components/ui/kit";
import { api, ApiError } from "@/lib/api";
import { dateTime, plural, rub } from "@/lib/format";
import { useFieldErrors } from "@/lib/hooks";
import { useTitle } from "@/lib/page";
import { useSession } from "@/lib/session";

const TABS = [["overview", "Сводка"], ["docs", "Документы"], ["orders", "Заказы"], ["promo", "Промокоды"], ["ai", "Нейросеть"], ["users", "Пользователи"]] as const;
const ORDER_STATUS: Record<string, { label: string; tone: "ok" | "warn" | "bad" | "neutral" }> = {
  new: { label: "Не оплачен", tone: "neutral" }, pending: { label: "Ждёт оплаты", tone: "warn" }, paid: { label: "Оплачен", tone: "ok" },
  free: { label: "Бесплатно", tone: "ok" }, canceled: { label: "Отменён", tone: "bad" }, refunded: { label: "Возврат", tone: "neutral" },
};

function useLoad<T>(path: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const reload = useCallback(() => {
    api<T>(path).then((d) => { setData(d); setError(null); }).catch((e: ApiError) => setError(e));
  }, [path]);
  useEffect(reload, [reload]);
  return { data, error, reload };
}

function Failure({ error, onRetry }: { error: ApiError; onRetry: () => void }) {
  return (
    <Alert tone="bad" action={error.need === "2fa"
      ? <ButtonLink to="/security" size="sm" variant="secondary">Включить вход по коду</ButtonLink>
      : <Button size="sm" variant="secondary" onClick={onRetry}>Повторить</Button>}>{error.message}</Alert>
  );
}

const Loading = () => <div className="flex flex-col gap-2" role="status" aria-label="Загружаем">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-14" />)}</div>;
const Section = ({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) => (
  <section className="mt-10 first:mt-0">
    <div className="mb-3 flex flex-wrap items-center justify-between gap-3"><h2 className="text-[22px] leading-tight">{title}</h2>{aside}</div>
    {children}
  </section>
);
const Empty = ({ children }: { children: ReactNode }) => <p className="rounded-[var(--radius-control)] bg-ice/60 px-4 py-3 text-base text-muted">{children}</p>;

/* ---------- сводка ---------- */
type Overview = {
  users: number; users_week: number; docs: number; docs_hidden: number; waiting: number;
  paid: { count: number; sum: number }; month: { sum: number }; plus: { active: number; sum: number; month: number }; drafts_day: { count: number; failed: number };
  orders: { created_at: number; title: string; amount: number; status: string }[];
  people: { name: string; email: string; created_at: number; confirmed: boolean }[];
};

function OverviewTab() {
  const { me, logout } = useSession();
  const { data: d, error, reload } = useLoad<Overview>("admin/overview");
  if (error) return <Failure error={error} onRetry={reload} />;
  if (!d) return <Loading />;
  const kpis: [string, string, string?][] = [
    [rub(d.paid.sum), "Выручка всего", `${d.paid.count} ${plural(d.paid.count, "оплаченный документ", "оплаченных документа", "оплаченных документов")}`],
    [rub(d.month.sum), "За 30 дней"],
    [String(d.waiting), "Ждут оплаты"],
    [String(d.users), "Клиентов", `Новых за 7 дней: ${d.users_week}`],
    [String(d.drafts_day.count), "Черновиков за сутки", d.drafts_day.failed ? `Ошибок: ${d.drafts_day.failed}` : undefined],
    [String(d.docs), "Документов в каталоге", d.docs_hidden ? `Снято: ${d.docs_hidden}` : undefined],
    [String(d.plus.active), "Подписчиков Лига Плюс"],
    [rub(d.plus.month), "Подписки за 30 дней", `Всего: ${rub(d.plus.sum)}`],
  ];
  return (
    <>
      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-[var(--radius-panel)] border border-line bg-line lg:grid-cols-4">
        {kpis.map(([value, label, note]) => (
          <div key={label} className="bg-surface p-4">
            <dt className="text-sm text-muted">{label}</dt>
            <dd className="mt-1 text-2xl font-bold tracking-tight tabular-nums">{value}</dd>
            {note && <dd className="mt-0.5 text-sm text-muted">{note}</dd>}
          </div>
        ))}
      </dl>
      <Section title="Последние заказы" aside={<Link className="text-link text-base" to="/admin/orders">Все заказы</Link>}>
        {d.orders.length ? (
          <ul>{d.orders.map((o, i) => (
            <li key={i} className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-line py-2.5 text-base">
              <span className="min-w-0 flex-1 basis-60 font-medium">{o.title}</span>
              <span className="text-sm text-muted">{dateTime(o.created_at)}</span>
              <span className="tabular-nums">{rub(o.amount)}</span>
              <Badge tone={ORDER_STATUS[o.status]?.tone ?? "neutral"}>{ORDER_STATUS[o.status]?.label ?? o.status}</Badge>
            </li>
          ))}</ul>
        ) : <Empty>Заказов пока нет.</Empty>}
      </Section>
      <Section title="Новые пользователи" aside={<Link className="text-link text-base" to="/admin/users">Все пользователи</Link>}>
        {d.people.length ? (
          <ul>{d.people.map((u, i) => (
            <li key={i} className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-line py-2.5 text-base">
              <b className="font-medium">{u.name}</b><span className="min-w-0 flex-1 text-muted">{u.email}</span>
              <span className="text-sm text-muted">{dateTime(u.created_at)}</span>
              {!u.confirmed && <Badge tone="warn">Почта не подтверждена</Badge>}
            </li>
          ))}</ul>
        ) : <Empty>Пока никого.</Empty>}
      </Section>
      <Section title="Администратор">
        <p className="text-base text-muted">{me?.email}</p>
        <div className="mt-3 flex flex-wrap gap-2">
          <ButtonLink to="/security" size="sm" variant="secondary">Безопасность и устройства</ButtonLink>
          <Button size="sm" variant="ghost" onClick={() => void logout()}>Выйти</Button>
        </div>
      </Section>
    </>
  );
}

/* ---------- заказы ---------- */
function OrdersTab() {
  const { data, error, reload } = useLoad<{ orders: { created_at: number; slug: string; title: string; amount: number; status: string; email: string; wiped: boolean }[] }>("admin/doc-orders");
  if (error) return <Failure error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  return (
    <Section title="Заказы документов" aside={<span className="text-sm text-muted">Последние {data.orders.length}</span>}>
      {data.orders.length ? (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-left text-base">
            <thead><tr className="border-b border-line-strong text-sm text-muted"><th scope="col" className="py-2 pr-4 font-medium">Документ</th><th scope="col" className="py-2 pr-4 font-medium">Покупатель</th><th scope="col" className="py-2 pr-4 font-medium">Дата</th><th scope="col" className="py-2 pr-4 text-right font-medium">Сумма</th><th scope="col" className="py-2 font-medium">Статус</th></tr></thead>
            <tbody>
              {data.orders.map((r, i) => (
                <tr key={i} className="border-b border-line">
                  <td className="py-2.5 pr-4"><Link className="hover:underline underline-offset-3" to={`/admin/doc/${r.slug}`}>{r.title}</Link></td>
                  <td className="py-2.5 pr-4 text-muted">{r.email}{r.wiped ? ", данные удалены" : ""}</td>
                  <td className="py-2.5 pr-4 whitespace-nowrap text-muted">{dateTime(r.created_at)}</td>
                  <td className="py-2.5 pr-4 text-right tabular-nums">{rub(r.amount)}</td>
                  <td className="py-2.5"><Badge tone={ORDER_STATUS[r.status]?.tone ?? "neutral"}>{ORDER_STATUS[r.status]?.label ?? r.status}</Badge></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Empty>Заказов пока нет.</Empty>}
    </Section>
  );
}

/* ---------- пользователи ---------- */
type AdminUser = { id: number; name: string; email: string; phone?: string; role: string; blocked: boolean; confirmed: boolean; created_at: number; paid: number; drafts: number };

function UsersTab() {
  const { me } = useSession();
  const toast = useToast();
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [blocking, setBlocking] = useState<AdminUser | null>(null);
  useEffect(() => { const t = setTimeout(() => setDebounced(query), 300); return () => clearTimeout(t); }, [query]);
  const { data, error, reload } = useLoad<{ users: AdminUser[] }>("admin/users?q=" + encodeURIComponent(debounced));
  const change = async (id: number, body: object) => {
    try { await api(`admin/users/${id}`, body); toast("Изменения сохранены."); reload(); }
    catch (e) { toast(e instanceof ApiError ? e.message : "Не получилось сохранить.", { tone: "bad" }); }
  };
  return (
    <Section title="Пользователи" aside={data && <span className="text-sm text-muted tabular-nums">{data.users.length}</span>}>
      <div className="relative mb-4 max-w-[420px]">
        <Search className="pointer-events-none absolute left-3 top-1/2 size-[18px] -translate-y-1/2 text-muted" aria-hidden="true" />
        <input type="search" aria-label="Найти пользователя" placeholder="Почта или имя" value={query} onChange={(e) => setQuery(e.target.value)} className={clsx(controlClass, "pl-10")} />
      </div>
      {error && <Failure error={error} onRetry={reload} />}
      {!data && !error && <Loading />}
      {data?.users.length === 0 && <Empty>По запросу никого нет.</Empty>}
      <ul>
        {data?.users.map((u) => (
          <li key={u.id} className="border-b border-line py-3">
            <div className="flex flex-wrap items-center gap-2">
              <b className="font-semibold">{u.name}</b>
              {u.role === "admin" && <Badge tone="ok">Администратор</Badge>}
              {u.blocked && <Badge tone="bad">Заблокирован</Badge>}
              {!u.confirmed && <Badge tone="warn">Почта не подтверждена</Badge>}
            </div>
            <p className="mt-0.5 text-sm text-muted">{u.email}{u.phone ? `, ${u.phone}` : ""}. С {dateTime(u.created_at)}, оплачено: {u.paid}, черновиков: {u.drafts}.</p>
            {u.id !== me?.id && (
              <div className="mt-2 flex flex-wrap gap-2">
                {u.blocked ? <Button size="sm" variant="secondary" onClick={() => void change(u.id, { blocked: false })}>Разблокировать</Button>
                  : <Button size="sm" variant="danger-outline" onClick={() => setBlocking(u)}>Заблокировать</Button>}
                <Button size="sm" variant="ghost" onClick={() => void change(u.id, { role: u.role === "admin" ? "client" : "admin" })}>{u.role === "admin" ? "Снять права администратора" : "Сделать администратором"}</Button>
              </div>
            )}
          </li>
        ))}
      </ul>
      <ConfirmDialog open={!!blocking} title={`Заблокировать ${blocking?.name ?? ""}?`} confirm="Заблокировать" onClose={() => setBlocking(null)}
        onConfirm={() => { if (blocking) void change(blocking.id, { blocked: true }); setBlocking(null); }}>Пользователь не сможет войти, пока его не разблокируют.</ConfirmDialog>
    </Section>
  );
}

/* ---------- документы ---------- */
type AdminDocRow = { slug: string; title: string; category_name: string; tier: string; price: number; published: boolean; edited: boolean; popular: boolean };
type DocsList = { documents: AdminDocRow[]; paid: { count: number; sum: number }; prices: Record<string, number>; categories: { id: string; name: string }[]; tiers: Record<string, string> };
const TIER: Record<string, string> = { simple: "Простой", standard: "Обычный", complex: "Сложный" };

function DocsTab() {
  const navigate = useNavigate();
  const toast = useToast();
  const { data: d, error, reload } = useLoad<DocsList>("admin/docs?kind=client");
  const [query, setQuery] = useState("");
  const [title, setTitle] = useState("");
  const [creating, setCreating] = useState(false);
  if (error) return <Failure error={error} onRetry={reload} />;
  if (!d) return <Loading />;
  const q = query.trim().toLowerCase();
  const rows = d.documents.filter((x) => !q || `${x.title} ${x.slug} ${x.category_name}`.toLowerCase().includes(q));
  const create = async () => {
    if (!title.trim()) { toast("Введите название.", { tone: "bad" }); return; }
    setCreating(true);
    try {
      const r = await api<{ slug: string }>("admin/docs-new", { kind: "client", title: title.trim() });
      navigate(`/admin/doc/${r.slug}`);
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "Не получилось создать документ.", { tone: "bad" });
      setCreating(false);
    }
  };
  return (
    <Section title={`Документы (${d.documents.length})`} aside={<span className="text-sm text-muted">Оплачено {d.paid.count} на {rub(d.paid.sum)}</span>}>
      <p className="mb-4 max-w-[720px] text-base text-muted">Цены по сложности: простой {rub(d.prices.simple)}, обычный {rub(d.prices.standard)}, сложный {rub(d.prices.complex)}. Цену конкретного документа можно изменить в карточке.</p>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative min-w-0 flex-1 basis-60">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-[18px] -translate-y-1/2 text-muted" aria-hidden="true" />
          <input type="search" aria-label="Найти документ" placeholder="Найти по названию" value={query} onChange={(e) => setQuery(e.target.value)} className={clsx(controlClass, "pl-10")} />
        </div>
        <form className="flex min-w-0 flex-1 basis-72 gap-2" onSubmit={(e) => { e.preventDefault(); void create(); }}>
          <input aria-label="Название нового документа" placeholder="Название нового документа" value={title} onChange={(e) => setTitle(e.target.value)} className={clsx(controlClass, "min-w-0 flex-1")} />
          <Button type="submit" variant="secondary" loading={creating}>Создать</Button>
        </form>
      </div>
      {rows.length === 0 && <Empty>По запросу документов нет.</Empty>}
      <ul>
        {rows.map((x) => (
          <li key={x.slug}>
            <Link to={`/admin/doc/${x.slug}`} className="group flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-line py-2.5 transition-colors hover:bg-ice/50 sm:-mx-3 sm:px-3">
              <span className="min-w-0 flex-1 basis-72">
                <b className="block font-semibold leading-snug group-hover:text-brand-deep">{x.title}</b>
                <small className="text-sm text-muted">{x.category_name}, {(TIER[x.tier] ?? x.tier).toLowerCase()}</small>
              </span>
              {!x.published && <Badge tone="warn">Снят</Badge>}
              {x.edited && <Badge>Изменён</Badge>}
              {x.popular && <Badge tone="brand">Популярный</Badge>}
              <span className="font-semibold tabular-nums">{x.price ? rub(x.price) : "Бесплатно"}</span>
            </Link>
          </li>
        ))}
      </ul>
    </Section>
  );
}

/* ---------- карточка документа ---------- */
type AdminDoc = {
  slug: string; kind: string; title: string; category: string; tier: string; price: number; sort: number; published: boolean; popular: boolean; seed_id?: string;
  summary: string; when_text: string; need: string[]; articles: string; synonyms: string; faq: { q: string; a: string }[]; body: string[]; fields: unknown[]; guide: unknown;
};
const faqText = (faq: AdminDoc["faq"]) => (faq || []).map((x) => `${x.q}\n${x.a}`).join("\n\n");
const faqParse = (text: string) => text.split(/\n\s*\n/).map((b) => b.trim()).filter(Boolean).map((b) => {
  const [q, ...a] = b.split("\n");
  return { q: q.trim(), a: a.join(" ").trim() };
}).filter((x) => x.q && x.a);

function DocEditor() {
  const { slug = "" } = useParams();
  useTitle("Карточка документа");
  const toast = useToast();
  const [lists, setLists] = useState<DocsList | null>(null);
  const [v, setV] = useState<Record<string, string | boolean> | null>(null);
  const [meta, setMeta] = useState<{ title: string; seed: boolean } | null>(null);
  const [loadError, setLoadError] = useState("");
  const [saving, setSaving] = useState(false);
  const [askReset, setAskReset] = useState(false);
  const [preview, setPreview] = useState<{ html: string; duty?: string } | null>(null);
  const form = useFieldErrors();

  const load = useCallback(() => {
    Promise.all([api<AdminDoc>(`admin/docs/${encodeURIComponent(slug)}`), api<DocsList>("admin/docs?kind=client")]).then(([d, l]) => {
      setLists(l);
      setMeta({ title: d.title, seed: !!d.seed_id });
      setV({
        title: d.title, category: d.category, tier: d.tier, price: String(d.price), sort: String(d.sort), published: !!d.published, popular: !!d.popular,
        summary: d.summary, when_text: d.when_text, need: (d.need || []).join("\n"), articles: d.articles, synonyms: d.synonyms, faq: faqText(d.faq),
        body: (d.body || []).join("\n"), fields: JSON.stringify(d.fields, null, 1), guide: JSON.stringify(d.guide || {}, null, 1),
      });
    }).catch((e: ApiError) => setLoadError(e.message));
  }, [slug]);
  useEffect(load, [load]);

  if (loadError) return <Alert tone="bad">{loadError}</Alert>;
  if (!v || !lists || !meta) return <Loading />;

  const str = (k: string) => String(v[k] ?? "");
  const bind = (k: string) => ({ value: str(k), error: form.errors[k], onChange: (e: { target: { value: string } }) => { setV({ ...v, [k]: e.target.value }); form.clearField(k); } });
  const collect = () => ({
    title: str("title"), category: str("category"), tier: str("tier"), price: str("price"), sort: str("sort"), published: !!v.published, popular: !!v.popular,
    summary: str("summary"), when_text: str("when_text"), articles: str("articles"), synonyms: str("synonyms"), fields: str("fields"), guide: str("guide"),
    need: str("need").split("\n").map((s) => s.trim()).filter(Boolean), faq: faqParse(str("faq")), body: str("body").replace(/\r/g, "").split("\n"),
  });
  const save = async () => {
    form.clear();
    setSaving(true);
    try {
      await api(`admin/docs/${encodeURIComponent(slug)}`, collect());
      toast("Документ сохранён.");
      setMeta({ ...meta, title: str("title") });
    } catch (e) { form.take(e); }
    setSaving(false);
  };
  const showPreview = async () => {
    form.clear();
    try {
      const r = await api<{ preview: string; analysis?: { duty?: { text: string } } }>(`admin/docs/${encodeURIComponent(slug)}/preview`, { doc: collect(), values: {} });
      setPreview({ html: r.preview, duty: r.analysis?.duty?.text });
      requestAnimationFrame(() => document.getElementById("adm-preview")?.scrollIntoView({ behavior: "smooth" }));
    } catch (e) { form.take(e); }
  };
  const reset = async () => {
    try {
      await api(`admin/docs/${encodeURIComponent(slug)}/reset`, {});
      toast("Исходный текст возвращён.");
      setAskReset(false);
      load();
    } catch (e) { toast(e instanceof ApiError ? e.message : "Не получилось вернуть текст.", { tone: "bad" }); setAskReset(false); }
  };
  const mono = "font-mono text-sm";

  return (
    <div>
      <Crumbs items={[{ label: "Панель", to: "/admin" }, { label: "Документы", to: "/admin/docs" }, { label: meta.title }]} />
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h1 className="text-[28px] leading-tight sm:text-[36px]">{meta.title}</h1>
        <ButtonLink external to={`/dokumenty/${slug}`} target="_blank" rel="noopener" size="sm" variant="secondary"><ExternalLink aria-hidden="true" />Открыть на сайте</ButtonLink>
      </div>
      <form noValidate className="mt-6 flex max-w-[860px] flex-col" onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <Section title="Публикация">
          <div className="flex flex-col gap-4">
            <TextField id="ad_title" label="Название" maxLength={200} {...bind("title")} />
            <div className="grid gap-4 sm:grid-cols-2">
              <SelectField id="ad_category" label="Раздел каталога" options={lists.categories.map((c) => ({ value: c.id, label: c.name }))} value={str("category")} error={form.errors.category} onChange={(e) => setV({ ...v, category: e.target.value })} />
              <SelectField id="ad_tier" label="Сложность" options={Object.keys(lists.tiers).map((t) => ({ value: t, label: `${lists.tiers[t]}, ${rub(lists.prices[t])}` }))} value={str("tier")} error={form.errors.tier}
                onChange={(e) => {
                  /* Смена сложности подставляет её цену, если цену ещё не трогали. */
                  const untouched = Number(str("price")) === lists.prices[str("tier")];
                  setV({ ...v, tier: e.target.value, price: untouched ? String(lists.prices[e.target.value]) : str("price") });
                }} />
              <TextField id="ad_price" label="Цена, ₽" inputMode="numeric" hint="0 значит бесплатно." {...bind("price")} />
              <TextField id="ad_sort" label="Порядок" inputMode="numeric" hint="Меньше значит выше в списке." {...bind("sort")} />
            </div>
            <div className="flex flex-wrap gap-x-6 gap-y-2">
              <CheckField id="ad_published" label="Опубликован" checked={!!v.published} onChange={(e) => setV({ ...v, published: e.target.checked })} />
              <CheckField id="ad_popular" label="Популярный" checked={!!v.popular} onChange={(e) => setV({ ...v, popular: e.target.checked })} />
            </div>
          </div>
        </Section>
        <Section title="Описание на странице">
          <div className="flex flex-col gap-4">
            <TextArea id="ad_summary" label="Коротко" rows={2} {...bind("summary")} />
            <TextArea id="ad_when_text" label="Когда нужен" rows={3} {...bind("when_text")} />
            <TextArea id="ad_need" label="Что подготовить" rows={4} hint="Каждый пункт с новой строки." {...bind("need")} />
            <TextField id="ad_articles" label="Нормы" {...bind("articles")} />
            <TextArea id="ad_synonyms" label="Синонимы для поиска" rows={2} hint="Как люди описывают ситуацию своими словами, через запятую." {...bind("synonyms")} />
            <TextArea id="ad_faq" label="Вопросы и ответы" rows={6} hint="Вопрос на первой строке, ответ ниже, между вопросами пустая строка." {...bind("faq")} />
          </div>
        </Section>
        <Section title="Текст документа">
          <p className="mb-3 text-base text-muted">Строка значит абзац. <code className={mono}>#</code> заголовок, <code className={mono}>##</code> подзаголовок, <code className={mono}>&gt;</code> справа, <code className={mono}>&lt;&gt;слева|справа</code>, <code className={mono}>- </code> пункт, <code className={mono}>?поле</code> строка только если поле заполнено, <code className={mono}>!поле</code> если пусто, <code className={mono}>+ </code> продолжение абзаца. Подстановки: <code className={mono}>{"{{поле}}"}</code>, <code className={mono}>{"{{client.gen}}"}</code>, <code className={mono}>{"{{sum.text}}"}</code>, <code className={mono}>{"{{date.long}}"}</code>.</p>
          <div className="flex flex-col gap-4">
            <TextArea id="ad_body" label="Текст" rows={18} spellCheck={false} inputClass={mono} {...bind("body")} />
            <TextArea id="ad_fields" label="Поля анкеты (JSON)" rows={12} spellCheck={false} inputClass={mono} hint="Типы: text, textarea, date, money, select (options), check, person (with: reg, phone, email, passport, passport_issued, birth)." {...bind("fields")} />
            <TextArea id="ad_guide" label="Памятка и расчёты (JSON)" rows={12} spellCheck={false} inputClass={mono} hint="steps, collect, deadlines (label, n, unit: days, workdays, months, years, from, note), where, court, duty (kind: none, fixed, property, order, consumer, amount, value), tips." {...bind("guide")} />
          </div>
        </Section>
        {form.general && <Alert className="mt-5" tone="bad">{form.general}</Alert>}
        <div className="sticky bottom-0 z-10 -mx-4 mt-6 flex flex-wrap items-center gap-2 border-t border-line bg-page/95 px-4 py-3 backdrop-blur-sm sm:mx-0 sm:px-0">
          <Button type="submit" loading={saving} loadingLabel="Сохраняем…">Сохранить</Button>
          <Button variant="secondary" onClick={() => void showPreview()}>Предпросмотр</Button>
          {meta.seed && <Button variant="ghost" onClick={() => setAskReset(true)}>Вернуть исходный текст</Button>}
        </div>
      </form>
      {preview && (
        <section id="adm-preview" className="mt-10 max-w-[860px]" aria-labelledby="adm-preview-h">
          <h2 id="adm-preview-h" className="text-[22px] leading-tight">Предпросмотр с пустой анкетой</h2>
          <div className="mt-3 rounded-[var(--radius-panel)] border border-line bg-surface px-5 py-8 shadow-paper sm:px-12"><div className="paper" dangerouslySetInnerHTML={{ __html: preview.html }} /></div>
          {preview.duty && <p className="mt-3 text-base text-muted">Госпошлина: {preview.duty}</p>}
        </section>
      )}
      <ConfirmDialog open={askReset} title="Вернуть исходный текст?" confirm="Вернуть" onClose={() => setAskReset(false)} onConfirm={() => void reset()}>Все правки этого документа пропадут.</ConfirmDialog>
    </div>
  );
}

/* ---------- нейросеть ---------- */
type AiAdmin = {
  settings: Record<string, string>;
  defaults: Record<string, string>;
  providers: { id: string; name: string; host: string }[];
  active: { provider: string; model: string; ready: boolean; key_source: string; key_tail: string };
  today: number;
  drafts: { created_at: number; title: string; email: string; status: string; chars: number; seconds: number; revisions: number; error: string }[];
};

/* ---------- промокоды ---------- */
type PromoRow = { code: string; kind: "percent" | "amount"; value: number; first_only: number; max_uses: number; used: number; expires_at: number; active: number; note: string };

function PromoTab() {
  const toast = useToast();
  const { data, error, reload } = useLoad<{ codes: PromoRow[] }>("admin/promo");
  const [f, setF] = useState({ kind: "percent", value: "30", first_only: true, max_uses: "0", days: "0", count: "1", code: "", note: "" });
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState<string[]>([]);
  const [err, setErr] = useState("");
  const set = (k: string) => (e: { target: { value: string } }) => setF((p) => ({ ...p, [k]: e.target.value }));
  if (error) return <Failure error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const create = async () => {
    setBusy(true);
    setErr("");
    try {
      const r = await api<{ codes: string[] }>("admin/promo", f);
      setMade(r.codes);
      toast("Коды выпущены");
      reload();
    } catch (e) { setErr(e instanceof ApiError ? e.message : "Не получилось выпустить код."); }
    finally { setBusy(false); }
  };
  const toggle = async (code: string) => { await api(`admin/promo/${code}/toggle`, {}); reload(); };
  return (
    <>
      <Section title="Выпустить промокод">
        <div className="grid max-w-[720px] gap-4 sm:grid-cols-2">
          <SelectField id="pr-kind" label="Вид скидки" value={f.kind} onChange={set("kind")} options={[{ value: "percent", label: "Процент от цены" }, { value: "amount", label: "Сумма в рублях (подарочный код)" }]} />
          <TextField id="pr-value" label={f.kind === "percent" ? "Скидка, %" : "Скидка, ₽"} inputMode="numeric" value={f.value} onChange={set("value")} />
          <TextField id="pr-max" label="Сколько раз можно применить" hint="0 — без ограничений; подарочный код обычно 1" inputMode="numeric" value={f.max_uses} onChange={set("max_uses")} />
          <TextField id="pr-days" label="Действует дней" hint="0 — без срока" inputMode="numeric" value={f.days} onChange={set("days")} />
          <TextField id="pr-count" label="Сколько кодов" hint="Каждый получит случайное имя" inputMode="numeric" value={f.count} onChange={set("count")} />
          <TextField id="pr-code" label="Своё имя кода" hint="Например, ПЕРВЫЙ30. Только если кодов один" value={f.code} onChange={set("code")} />
          <TextField id="pr-note" className="sm:col-span-2" label="Заметка" value={f.note} onChange={set("note")} />
          <div className="sm:col-span-2"><CheckField id="pr-first" checked={f.first_only} onChange={(e) => setF((p) => ({ ...p, first_only: e.target.checked }))} label="Только на первый документ (если у покупателя нет оплаченных)" /></div>
        </div>
        {err && <Alert tone="bad" className="mt-4 max-w-[720px]">{err}</Alert>}
        <Button className="mt-4" loading={busy} onClick={() => void create()}>Выпустить</Button>
        {made.length > 0 && <pre className="mt-4 max-w-[720px] overflow-x-auto rounded-[var(--radius-control)] bg-ice p-3 text-sm select-all">{made.join("\n")}</pre>}
      </Section>
      <Section title="Все коды" aside={<span className="text-sm text-muted">{data.codes.length}</span>}>
        {data.codes.length ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-base">
              <thead><tr className="border-b border-line-strong text-sm text-muted"><th scope="col" className="py-2 pr-4 font-medium">Код</th><th scope="col" className="py-2 pr-4 font-medium">Скидка</th><th scope="col" className="py-2 pr-4 font-medium">Условия</th><th scope="col" className="py-2 pr-4 font-medium">Использовано</th><th scope="col" className="py-2 font-medium">Статус</th></tr></thead>
              <tbody>
                {data.codes.map((c) => {
                  const over = (c.expires_at && c.expires_at * 1000 < Date.now()) || (c.max_uses && c.used >= c.max_uses);
                  return (
                    <tr key={c.code} className="border-b border-line">
                      <td className="py-2.5 pr-4 font-mono text-sm select-all">{c.code}{c.note && <span className="block font-sans text-xs text-muted">{c.note}</span>}</td>
                      <td className="py-2.5 pr-4 tabular-nums">{c.kind === "percent" ? `${c.value}%` : rub(c.value)}</td>
                      <td className="py-2.5 pr-4 text-sm text-muted">{c.first_only ? "первый документ" : "любой заказ"}{c.expires_at ? `, до ${dateTime(c.expires_at).split(",")[0]}` : ""}</td>
                      <td className="py-2.5 pr-4 tabular-nums">{c.used}{c.max_uses ? ` из ${c.max_uses}` : ""}</td>
                      <td className="py-2.5"><button type="button" onClick={() => void toggle(c.code)} className="cursor-pointer">
                        <Badge tone={!c.active ? "neutral" : over ? "warn" : "ok"}>{!c.active ? "Выключен" : over ? "Закончился" : "Действует"}</Badge></button></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : <Empty>Кодов пока нет.</Empty>}
      </Section>
    </>
  );
}

function AiTab() {
  const toast = useToast();
  const { data: d, error, reload } = useLoad<AiAdmin>("admin/ai");
  const [s, setS] = useState<Record<string, string>>({});
  const [key, setKey] = useState("");
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testOut, setTestOut] = useState("");
  useEffect(() => {
    if (d) setS({ ...d.settings, ai_provider: d.active.provider, ai_model: d.active.model || "" });
  }, [d]);
  if (error) return <Failure error={error} onRetry={reload} />;
  if (!d || !Object.keys(s).length) return <Loading />;
  const a = d.active;
  const keyNote = a.key_source === "env" ? "Ключ задан в окружении сервера (AI_SERVICE_KEY), поле его не меняет."
    : a.key_tail ? `Ключ сохранён, оканчивается на …${a.key_tail}. Чтобы заменить, вставьте новый.` : "Ключа пока нет.";
  const save = async () => {
    setSaving(true);
    try {
      const payload: { settings: Record<string, string>; key?: string } = { settings: s };
      if (key.trim() && a.key_source !== "env") payload.key = key.trim();
      await api("admin/ai", payload);
      toast("Настройки сохранены.");
      setKey("");
      reload();
    } catch (e) { toast(e instanceof ApiError ? e.message : "Не получилось сохранить.", { tone: "bad" }); }
    setSaving(false);
  };
  const test = async () => {
    setTesting(true);
    setTestOut("Отправляем короткий запрос…");
    try {
      const r = await api<{ ok: boolean; model?: string; answer?: string; seconds?: number; error?: string; detail?: string }>("admin/ai/test", {});
      setTestOut(r.ok ? `Связь есть: ${r.model} ответила «${r.answer}» за ${r.seconds} с.` : `Ошибка: ${r.error}${r.detail ? ` (${r.detail})` : ""}`);
    } catch (e) { setTestOut("Ошибка: " + (e instanceof ApiError ? e.message : "нет ответа")); }
    setTesting(false);
  };
  const num = (k: string, label: string) => <TextField key={k} id={`ai_${k}`} type="number" min={0} inputMode="numeric" label={label} value={s[k] ?? ""} onChange={(e) => setS({ ...s, [k]: e.target.value })} />;
  return (
    <>
      <Section title="Нейросеть" aside={<Badge tone={a.ready ? "ok" : "warn"}>{a.ready ? "Работает" : "Выключена"}</Badge>}>
        <p className="mb-5 max-w-[720px] text-base text-muted">Черновики документов по описанию и доработка документов по анкете. Сегодня составлено: {d.today}.</p>
        <form noValidate className="flex max-w-[860px] flex-col gap-5" onSubmit={(e) => { e.preventDefault(); void save(); }}>
          <CheckField id="ai_enabled" label="Включить составление документов нейросетью" checked={s.ai_enabled === "1"} onChange={(e) => setS({ ...s, ai_enabled: e.target.checked ? "1" : "0" })} />
          <CheckField id="ai_orders" label="Дорабатывать документы по анкете нейросетью: клиент получает текст, переписанный юридическим языком" checked={s.ai_orders === "1"} onChange={(e) => setS({ ...s, ai_orders: e.target.checked ? "1" : "0" })} />
          <div className="grid gap-4 sm:grid-cols-2">
            <SelectField id="ai_provider" label="Провайдер" options={d.providers.map((p) => ({ value: p.id, label: `${p.name} (${p.host})` }))} value={s.ai_provider} onChange={(e) => setS({ ...s, ai_provider: e.target.value })} />
            <TextField id="ai_model" label="Модель" hint="Точный идентификатор из кабинета провайдера." autoComplete="off" spellCheck={false} placeholder="deepseek-v4-pro" value={s.ai_model} onChange={(e) => setS({ ...s, ai_model: e.target.value })} />
          </div>
          <PasswordField id="ai_key" label="Ключ API" hint={`${keyNote} Ключ хранится отдельным файлом рядом с базой и в браузер не возвращается.`} autoComplete="off" disabled={a.key_source === "env"} value={key} onChange={(e) => setKey(e.target.value)} />
          <div className="grid gap-4 sm:grid-cols-3">
            {num("ai_client_daily", "Черновиков в день на клиента")}{num("ai_site_daily", "Всего на сайт в день")}{num("ai_max_tokens", "Предел ответа, токенов")}
          </div>
          <div className="border-t border-line">
            <Disclosure title="Промпт для клиентов">
              <TextArea id="ai_prompt_client" aria-label="Промпт для клиентов" rows={10} value={s.ai_prompt_client ?? ""} onChange={(e) => setS({ ...s, ai_prompt_client: e.target.value })} />
              <Button size="sm" variant="ghost" className="mt-2" onClick={() => setS({ ...s, ai_prompt_client: d.defaults.ai_prompt_client })}>Вернуть исходный</Button>
              <p className="mt-2 text-sm text-muted">Правила разметки документа сайт добавляет к промпту сам.</p>
            </Disclosure>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" loading={saving} loadingLabel="Сохраняем…">Сохранить</Button>
            <Button variant="secondary" loading={testing} onClick={() => void test()}>Проверить связь</Button>
          </div>
          {testOut && <p role="status" className="text-base text-muted">{testOut}</p>}
        </form>
      </Section>
      <Section title="Последние черновики">
        <p className="mb-3 text-base text-muted">Тексты черновиков здесь не показываются: только название, кто и сколько заняло.</p>
        {d.drafts.length ? (
          <ul>{d.drafts.map((r, i) => (
            <li key={i} className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-line py-2.5 text-base">
              <span className="min-w-0 flex-1 basis-60 font-medium">{r.title}</span>
              <span className="text-sm text-muted">{r.email}</span>
              <span className="text-sm text-muted">{dateTime(r.created_at)}</span>
              {r.status === "ok" ? <Badge tone="ok">{r.chars} зн., {Math.round(r.seconds)} с{r.revisions ? `, испр. ${r.revisions}` : ""}</Badge> : <><Badge tone="bad">Ошибка</Badge><span className="w-full text-sm text-danger">{r.error}</span></>}
            </li>
          ))}</ul>
        ) : <Empty>Черновиков пока нет.</Empty>}
      </Section>
    </>
  );
}

/* ---------- каркас панели ---------- */
export default function Admin() {
  useTitle("Панель");
  const { me, ready, refresh } = useSession();
  const navigate = useNavigate();
  const { tab = "overview", slug } = useParams();
  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    if (ready && !me) navigate("/login", { replace: true });
  }, [ready, me, navigate]);
  if (!ready || !me) return <PageSkeleton rows={4} />;
  if (me.role !== "admin") {
    return <div className="mx-auto w-full max-w-[640px] px-4 py-16 sm:px-8"><Alert tone="bad" action={<ButtonLink to="/me" size="sm" variant="secondary">В кабинет</ButtonLink>}>Этот раздел только для администратора.</Alert></div>;
  }
  return (
    <div className="mx-auto w-full max-w-[1200px] px-4 pt-6 pb-20 sm:px-8 sm:pt-8">
      {slug ? <DocEditor /> : (
        <>
          <h1 className="text-[32px] leading-tight sm:text-[44px]">Панель</h1>
          <nav aria-label="Разделы панели" className="no-scrollbar -mx-4 mt-4 flex gap-1 overflow-x-auto border-b border-line px-4 sm:mx-0 sm:px-0">
            {TABS.map(([id, name]) => (
              <NavLink key={id} to={`/admin/${id}`} aria-current={tab === id ? "page" : undefined}
                className={clsx("-mb-px whitespace-nowrap border-b-2 px-3 py-2.5 text-base font-medium transition-colors", tab === id ? "border-brand text-brand-deep" : "border-transparent text-muted hover:text-ink")}>{name}</NavLink>
            ))}
          </nav>
          <div className="mt-6">
            {tab === "docs" ? <DocsTab /> : tab === "orders" ? <OrdersTab /> : tab === "promo" ? <PromoTab /> : tab === "ai" ? <AiTab /> : tab === "users" ? <UsersTab /> : <OverviewTab />}
          </div>
        </>
      )}
    </div>
  );
}
