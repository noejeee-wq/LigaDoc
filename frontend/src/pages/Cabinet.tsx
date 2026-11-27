import { CheckCircle2, ChevronRight, FileClock, Monitor } from "lucide-react";
import { QRCodeSVG } from "qrcode.react";
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { PayDialog } from "@/components/PayDialog";
import { Button, ButtonLink } from "@/components/ui/Button";
import { CheckField, PasswordField, TextField } from "@/components/ui/Field";
import { Alert, Badge, ConfirmDialog, Crumbs, LoadError, PageSkeleton, Skeleton, useToast } from "@/components/ui/kit";
import { api, ApiError } from "@/lib/api";
import { latestDrafts, removeDraft } from "@/lib/drafts";
import { dateOnly, dateTime, rub } from "@/lib/format";
import { useFieldErrors } from "@/lib/hooks";
import { useTitle } from "@/lib/page";
import { useSession } from "@/lib/session";
import type { Me as MeType, PlusInfo } from "@/lib/types";
import { ConfirmEmail } from "./Auth";

const STATUS: Record<string, { label: string; tone: "ok" | "warn" | "bad" | "neutral" }> = {
  new: { label: "Ждёт оплаты", tone: "warn" }, pending: { label: "Проверяем оплату", tone: "warn" }, paid: { label: "Готов", tone: "ok" },
  free: { label: "Готов", tone: "ok" }, canceled: { label: "Оплата отменена", tone: "bad" }, refunded: { label: "Деньги возвращены", tone: "neutral" },
};

type Row = { key: string; url: string; title: string; created_at: number; status: { label: string; tone: "ok" | "warn" | "bad" | "neutral" | "brand" } };

function useRequireUser() {
  const { me, ready } = useSession();
  const navigate = useNavigate();
  useEffect(() => { if (ready && !me) { navigate("/login", { replace: true }); } }, [ready, me, navigate]);
  return { me, ready };
}

function Documents() {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [drafts, setDrafts] = useState(latestDrafts);
  const load = useCallback(() => {
    setFailed(false);
    Promise.all([
      api<{ orders: { id: string; url: string; title: string; created_at: number; status: string }[] }>("docs/my"),
      api<{ drafts: { id: string; url: string; title: string; created_at: number }[] }>("ai-docs/my"),
    ]).then(([orders, ai]) => {
      setRows([
        ...orders.orders.map((o) => ({ key: o.id, url: o.url, title: o.title, created_at: o.created_at, status: STATUS[o.status] ?? { label: o.status, tone: "neutral" as const } })),
        ...ai.drafts.map((d) => ({ key: d.id, url: d.url, title: d.title, created_at: d.created_at, status: { label: "Черновик нейросети", tone: "brand" as const } })),
      ].sort((a, b) => b.created_at - a.created_at));
    }).catch(() => setFailed(true));
  }, []);
  useEffect(load, [load]);

  return (
    <section aria-labelledby="docs-h">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="docs-h" className="text-[22px] leading-tight">Мои документы</h2>
        <ButtonLink to="/dokumenty" size="sm" variant="secondary">Новый документ</ButtonLink>
      </div>

      {drafts.length > 0 && (
        <ul className="mt-4 flex flex-col gap-2">
          {drafts.map((d) => (
            <li key={d.slug} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-[var(--radius-control)] bg-ice px-4 py-2.5">
              <FileClock className="size-5 shrink-0 text-brand-deep" aria-hidden="true" />
              <div className="min-w-0 flex-1 basis-48">
                <p className="text-base font-semibold leading-snug">{d.title}</p>
                <p className="text-sm text-muted">Анкета не закончена, ответы в этом браузере</p>
              </div>
              <ButtonLink to={`/dokumenty/${d.slug}/anketa`} size="sm">Продолжить</ButtonLink>
              <Button size="sm" variant="ghost" onClick={() => { removeDraft(d.slug); setDrafts(latestDrafts()); }}>Удалить</Button>
            </li>
          ))}
        </ul>
      )}

      {failed && <Alert className="mt-4" tone="bad" action={<Button size="sm" variant="secondary" onClick={load}>Повторить</Button>}>Список документов не загрузился.</Alert>}
      {!rows && !failed && <div className="mt-4 flex flex-col gap-2">{[0, 1].map((i) => <Skeleton key={i} className="h-16" />)}</div>}
      {rows && rows.length === 0 && !drafts.length && (
        <div className="mt-4 rounded-[var(--radius-panel)] border border-line bg-surface p-5">
          <p className="font-semibold">Здесь появятся оформленные документы</p>
          <p className="mt-1 text-base text-muted">Выберите готовую анкету или опишите задачу, и нейросеть составит черновик.</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <ButtonLink to="/dokumenty" size="sm">Открыть каталог</ButtonLink>
            <ButtonLink to="/dokumenty/ii" size="sm" variant="secondary">Описать задачу</ButtonLink>
          </div>
        </div>
      )}
      {rows && rows.length > 0 && (
        <ul className="mt-3">
          {rows.map((row) => (
            <li key={row.key}>
              <Link to={row.url} className="group flex items-center gap-3 border-b border-line py-3 transition-colors hover:bg-ice/50 sm:-mx-3 sm:px-3">
                <span className="min-w-0 flex-1">
                  <b className="block font-semibold leading-snug group-hover:text-brand-deep">{row.title}</b>
                  <small className="text-sm text-muted">{dateTime(row.created_at)}</small>
                </span>
                <Badge tone={row.status.tone}>{row.status.label}</Badge>
                <ChevronRight className="hidden size-[18px] shrink-0 text-faint sm:block" aria-hidden="true" />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Subscription() {
  const [info, setInfo] = useState<PlusInfo | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => { api<PlusInfo>("plus").then(setInfo).catch(() => setInfo(null)); }, []);
  if (!info) return null;
  const sub = info.subscription;
  return (
    <section aria-labelledby="plus-h">
      <h2 id="plus-h" className="text-[22px] leading-tight">Подписка Лига Плюс</h2>
      {sub?.active ? (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-x-6 gap-y-3 rounded-[var(--radius-panel)] border border-line bg-surface p-5">
          <div>
            <p className="flex flex-wrap items-center gap-2 font-semibold">Документы без ограничения по числу<Badge tone="ok">Активна</Badge></p>
            <p className="mt-1 text-sm text-muted">Действует до {dateOnly(sub.until)} и сама не продлевается. Оформлено по подписке: {sub.used}.</p>
          </div>
          <Button variant="secondary" size="sm" onClick={() => setOpen(true)}>Продлить</Button>
        </div>
      ) : (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-x-6 gap-y-3 rounded-[var(--radius-panel)] border border-line bg-surface p-5">
          <div>
            <p className="font-semibold">{sub ? "Подписка закончилась" : `Документы без ограничения по числу за ${rub(info.plan.month)} в месяц`}</p>
            <p className="mt-1 text-sm text-muted">Документы и пакеты из каталога на оплаченный срок. Сама не продлевается.</p>
          </div>
          <Button variant="secondary" size="sm" onClick={() => setOpen(true)}>Оформить</Button>
        </div>
      )}
      <PayDialog open={open} onClose={() => setOpen(false)} back="/me" />
    </section>
  );
}

function Profile({ me }: { me: MeType }) {
  const { setMe } = useSession();
  const toast = useToast();
  const [name, setName] = useState(me.name);
  const [phone, setPhone] = useState(me.phone ?? "");
  const [busy, setBusy] = useState(false);
  const form = useFieldErrors();
  const submit = async () => {
    form.clear();
    setBusy(true);
    try {
      const r = await api<{ me: MeType }>("me/profile", { name, phone });
      setMe(r.me);
      toast("Профиль сохранён.");
    } catch (e) { form.take(e); }
    setBusy(false);
  };
  return (
    <section aria-labelledby="profile-h">
      <h2 id="profile-h" className="text-[22px] leading-tight">Профиль</h2>
      <form noValidate className="mt-4 flex max-w-[440px] flex-col gap-4" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <TextField id="pname" label="Как к вам обращаться" value={name} error={form.errors.name} onChange={(e) => { setName(e.target.value); form.clearField("name"); }} />
        <TextField id="pphone" type="tel" label="Телефон" autoComplete="tel" value={phone} error={form.errors.phone} onChange={(e) => { setPhone(e.target.value); form.clearField("phone"); }} />
        {form.general && <Alert tone="bad">{form.general}</Alert>}
        <Button type="submit" variant="secondary" loading={busy} loadingLabel="Сохраняем…" className="self-start">Сохранить</Button>
      </form>
    </section>
  );
}

export function Me() {
  useTitle("Кабинет");
  const { me, ready } = useRequireUser();
  const { logout, refresh } = useSession();
  const navigate = useNavigate();
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  useEffect(() => { if (me?.role === "admin") navigate("/admin", { replace: true }); }, [me, navigate]);
  useEffect(() => {
    if (params.get("confirmed")) {
      toast("Почта подтверждена.");
      setParams({}, { replace: true });
      void refresh();
    }
  }, [params, setParams, toast, refresh]);
  if (!ready || !me) return <PageSkeleton rows={3} />;
  if (!me.confirmed) return <ConfirmEmail me={me} />;
  return (
    <div className="mx-auto w-full max-w-[860px] px-4 pt-8 pb-20 sm:px-8 sm:pt-12">
      <h1 className="text-[32px] leading-tight sm:text-[44px]">{me.name}</h1>
      <p className="mt-1 text-muted">{me.email}</p>
      <div className="mt-9 flex flex-col gap-12">
        <Documents />
        <Subscription />
        <Profile me={me} />
        <section aria-labelledby="sec-h">
          <h2 id="sec-h" className="text-[22px] leading-tight">Безопасность и данные</h2>
          <p className="mt-1.5 text-base text-muted">Вход по коду, устройства, выгрузка и удаление данных.</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <ButtonLink to="/security" variant="secondary" size="sm">Открыть настройки</ButtonLink>
            <Button variant="ghost" size="sm" onClick={() => void logout()}>Выйти</Button>
          </div>
        </section>
      </div>
    </div>
  );
}

type SessionsData = { totp: boolean; admin_needs_2fa?: boolean; sessions: { id: string; device: string; current: boolean; created?: number; last_seen?: number }[] };

function TwoFactor({ enabled, onChange }: { enabled: boolean; onChange: () => void }) {
  const toast = useToast();
  const [setup, setSetup] = useState<{ uri: string; secret: string } | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const form = useFieldErrors();

  const start = async () => {
    setBusy(true);
    try { setSetup(await api<{ uri: string; secret: string }>("me/2fa/setup", {})); }
    catch (e) { toast(e instanceof ApiError ? e.message : "Не получилось начать настройку.", { tone: "bad" }); }
    setBusy(false);
  };
  const confirm = async () => {
    form.clear();
    setBusy(true);
    try {
      await api("me/2fa/enable", { code });
      toast("Вход по коду включён. На других устройствах войдите заново.");
      setSetup(null);
      setCode("");
      onChange();
    } catch (e) { form.take(e); }
    setBusy(false);
  };
  const disable = async () => {
    form.clear();
    setBusy(true);
    try {
      await api("me/2fa/disable", { password, code });
      toast("Вход по коду отключён.");
      setPassword("");
      setCode("");
      onChange();
    } catch (e) { form.take(e); }
    setBusy(false);
  };

  return (
    <section aria-labelledby="tfa-h">
      <h2 id="tfa-h" className="text-[22px] leading-tight">Вход по коду из приложения</h2>
      {enabled ? (
        <>
          <p className="mt-2 flex items-center gap-2 text-base"><CheckCircle2 className="size-[18px] text-ok" aria-hidden="true" />Включён. При входе сайт спрашивает пароль и шестизначный код.</p>
          <details className="mt-3">
            <summary className="text-link w-fit text-base">Отключить вход по коду</summary>
            <form noValidate className="mt-3 flex max-w-[360px] flex-col gap-3" onSubmit={(e) => { e.preventDefault(); void disable(); }}>
              <PasswordField id="off-pass" label="Пароль" autoComplete="current-password" value={password} error={form.errors.password} onChange={(e) => setPassword(e.target.value)} />
              <TextField id="off-code" label="Код из приложения" inputMode="numeric" autoComplete="one-time-code" maxLength={8} value={code} error={form.errors.code} className="max-w-[200px]" onChange={(e) => setCode(e.target.value)} />
              {form.general && <Alert tone="bad">{form.general}</Alert>}
              <Button type="submit" variant="danger-outline" loading={busy} className="self-start">Отключить</Button>
            </form>
          </details>
        </>
      ) : setup ? (
        <div className="mt-3 flex flex-col gap-4">
          <p className="text-base text-muted">Отсканируйте QR-код приложением или введите ключ вручную, затем введите шестизначный код.</p>
          <div className="w-fit rounded-[var(--radius-control)] border border-line bg-white p-3"><QRCodeSVG value={setup.uri} size={176} fgColor="#17171a" /></div>
          <code className="w-fit rounded-md bg-ice px-2 py-1 font-mono text-sm break-all">{setup.secret.replace(/(.{4})/g, "$1 ").trim()}</code>
          <form noValidate className="flex max-w-[360px] flex-col gap-3" onSubmit={(e) => { e.preventDefault(); void confirm(); }}>
            <TextField id="on-code" label="Код из приложения" inputMode="numeric" autoComplete="one-time-code" maxLength={8} value={code} error={form.errors.code} className="max-w-[200px]" onChange={(e) => { setCode(e.target.value); form.clearField("code"); }} />
            {form.general && <Alert tone="bad">{form.general}</Alert>}
            <Button type="submit" loading={busy} className="self-start">Подтвердить и включить</Button>
          </form>
        </div>
      ) : (
        <>
          <p className="mt-2 max-w-[620px] text-base text-muted">Даже если пароль узнают, без телефона войти не получится. Подойдёт Яндекс Ключ, Google Authenticator или любое приложение с одноразовыми кодами.</p>
          <Button className="mt-3" loading={busy} onClick={() => void start()}>Включить</Button>
        </>
      )}
    </section>
  );
}

export function Security() {
  useTitle("Безопасность и данные");
  const { me, ready } = useRequireUser();
  const { refresh } = useSession();
  const toast = useToast();
  const [data, setData] = useState<SessionsData | null>(null);
  const [error, setError] = useState("");
  const [askDelete, setAskDelete] = useState(false);
  const [deleted, setDeleted] = useState(false);
  const [password, setPassword] = useState("");
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const form = useFieldErrors();

  const load = useCallback(() => {
    setError("");
    api<SessionsData>("me/sessions").then(setData).catch((e: ApiError) => setError(e.message));
  }, []);
  useEffect(() => { if (me) load(); }, [me, load]);

  const endSession = async (id?: string) => {
    try {
      const r = await api<{ closed?: number }>("me/sessions/logout", id ? { id } : { others: true });
      if (!id) toast(`Закрыто сеансов: ${r.closed ?? 0}.`);
      load();
    } catch (e) { toast(e instanceof ApiError ? e.message : "Не получилось закрыть сеанс.", { tone: "bad" }); }
  };

  const removeAccount = async () => {
    setBusy(true);
    form.clear();
    try {
      await api("me/delete", { password });
      setAskDelete(false);
      setDeleted(true);
      await refresh();
    } catch (e) {
      setAskDelete(false);
      form.take(e);
    }
    setBusy(false);
  };

  if (deleted) {
    return (
      <div className="mx-auto w-full max-w-[560px] px-4 py-16 sm:px-8">
        <h1 className="text-[32px] leading-tight">Учётная запись удалена</h1>
        <p className="mt-3 text-muted">Личные данные стёрты. На почту отправлено подтверждение.</p>
        <ButtonLink to="/" className="mt-5">На главную</ButtonLink>
      </div>
    );
  }
  if (error) return <LoadError message={error} onRetry={load} />;
  if (!ready || !me || !data) return <PageSkeleton rows={3} />;
  const back = me.role === "admin" ? { to: "/admin", label: "Панель" } : { to: "/me", label: "Кабинет" };

  return (
    <div className="mx-auto w-full max-w-[860px] px-4 pt-6 pb-20 sm:px-8">
      <Crumbs items={[back, { label: "Безопасность и данные" }]} />
      <h1 className="text-[32px] leading-tight sm:text-[44px]">Безопасность и данные</h1>
      {data.admin_needs_2fa && <Alert className="mt-4" tone="warn">Панель администратора откроется, когда вы включите вход по коду.</Alert>}
      <div className="mt-9 flex flex-col gap-12">
        <TwoFactor enabled={data.totp} onChange={() => { load(); void refresh(); }} />

        <section aria-labelledby="dev-h">
          <h2 id="dev-h" className="text-[22px] leading-tight">Где выполнен вход</h2>
          <ul className="mt-3">
            {data.sessions.map((s) => (
              <li key={s.id} className="flex items-center gap-3 border-b border-line py-3">
                <Monitor className="size-5 shrink-0 text-muted" aria-hidden="true" />
                <div className="min-w-0 flex-1">
                  <p className="font-semibold leading-snug">{s.device}{s.current && <Badge tone="ok" className="ml-2">Это устройство</Badge>}</p>
                  <p className="text-sm text-muted">{s.last_seen ? `Последний раз ${dateTime(s.last_seen)}` : s.created ? `Вход ${dateTime(s.created)}` : "Вход до обновления сайта"}</p>
                </div>
                {!s.current && <Button size="sm" variant="secondary" onClick={() => void endSession(s.id)}>Выйти</Button>}
              </li>
            ))}
          </ul>
          {data.sessions.length > 1 && <Button className="mt-3" size="sm" variant="secondary" onClick={() => void endSession()}>Выйти на всех других устройствах</Button>}
        </section>

        <section aria-labelledby="data-h">
          <h2 id="data-h" className="text-[22px] leading-tight">Мои данные</h2>
          <p className="mt-2 max-w-[640px] text-base text-muted">Файл со всеми сведениями, которые сайт хранит о вас: учётная запись, документы и оплаты. Как и сколько мы храним данные, написано в <a className="text-link" href="/privacy">политике</a>.</p>
          <ButtonLink external to="/api/me/export" download variant="secondary" size="sm" className="mt-3">Скачать мои данные</ButtonLink>
        </section>

        {me.role !== "admin" && (
          <section aria-labelledby="del-h">
            <h2 id="del-h" className="text-[22px] leading-tight">Удалить учётную запись</h2>
            <p className="mt-2 max-w-[640px] text-base text-muted">Имя, почта, телефон и тексты будут стёрты сразу, вход станет невозможен. Отменить удаление нельзя.</p>
            <form noValidate className="mt-3 flex max-w-[360px] flex-col gap-3" onSubmit={(e) => {
              e.preventDefault();
              form.clear();
              if (!sure) { toast("Отметьте, что понимаете последствия.", { tone: "bad" }); return; }
              setAskDelete(true);
            }}>
              <div data-f="password"><PasswordField id="del-pass" label="Пароль для подтверждения" autoComplete="current-password" value={password} error={form.errors.password} onChange={(e) => setPassword(e.target.value)} /></div>
              <CheckField id="del-sure" checked={sure} label="Понимаю, что учётную запись нельзя будет восстановить" onChange={(e) => setSure(e.target.checked)} />
              {form.general && <Alert tone="bad">{form.general}</Alert>}
              <Button type="submit" variant="danger-outline" className="self-start">Удалить учётную запись</Button>
            </form>
            <ConfirmDialog open={askDelete} title="Удалить учётную запись?" confirm="Удалить" loading={busy} onClose={() => setAskDelete(false)} onConfirm={() => void removeAccount()}>Все личные данные будут стёрты, отменить это нельзя.</ConfirmDialog>
          </section>
        )}
      </div>
    </div>
  );
}
