import { MailCheck } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Button, ButtonLink } from "@/components/ui/Button";
import { CheckField, PasswordField, TextField } from "@/components/ui/Field";
import { Alert, useToast } from "@/components/ui/kit";
import { api, ApiError } from "@/lib/api";
import { store } from "@/lib/format";
import { useFieldErrors } from "@/lib/hooks";
import { useTitle } from "@/lib/page";
import { useSession } from "@/lib/session";
import type { Me } from "@/lib/types";

const SOCIAL_ERRORS: Record<string, string> = {
  retry: "Вход через сервис не завершён. Попробуйте снова или войдите по почте.",
  password: "Войдите по почте и паролю. При необходимости восстановите пароль.",
  email: "Сервис не передал адрес почты. Зарегистрируйтесь по почте.",
  browser: "Откройте ссылку из письма в браузере, где вы вошли через сервис.",
};
const PROVIDERS = [["yandex", "Яндекс"], ["mail", "Mail.ru"], ["vk", "VK ID"]] as const;

function Shell({ title, lead, children }: { title: string; lead?: ReactNode; children: ReactNode }) {
  useTitle(title);
  return (
    <div className="mx-auto w-full max-w-[440px] px-4 pt-10 pb-20 sm:pt-16">
      <h1 className="text-[30px] leading-tight sm:text-[36px]">{title}</h1>
      {lead && <p className="mt-2 text-muted">{lead}</p>}
      <div className="mt-6">{children}</div>
    </div>
  );
}

function useAfterLogin() {
  const navigate = useNavigate();
  return (me: Me) => {
    const back = store.get("after");
    store.set("after", null);
    if (back && !/login|register|reset|forgot/.test(back)) { navigate(back.replace(/^#/, "")); return; }
    navigate(me.role === "admin" ? "/admin" : "/me");
  };
}

function Consent({ error, checked, onChange }: { error?: string; checked: boolean; onChange: (v: boolean) => void }) {
  const { meta } = useSession();
  return (
    <div data-f="agree">
      <CheckField id="agree" checked={checked} error={error} onChange={(e) => onChange(e.target.checked)}
        label={<>Даю <a className="text-link" href="/soglasie" target="_blank" rel="noopener">согласие</a> на обработку персональных данных по <a className="text-link" href={meta?.privacy_url || "/privacy"} target="_blank" rel="noopener">политике</a></>} />
    </div>
  );
}

/* Кнопки сервисов показываем, только когда сервис подключён: нерабочие кнопки только путают. */
function SocialButtons({ mode, agree, onNeedAgree }: { mode: "login" | "register"; agree: boolean; onNeedAgree: () => void }) {
  const { meta } = useSession();
  const [params] = useSearchParams();
  const [busy, setBusy] = useState("");
  const [status, setStatus] = useState("");
  const enabled = PROVIDERS.filter(([id]) => meta?.social_login?.[id]);
  const error = SOCIAL_ERRORS[params.get("social") ?? ""];
  const start = async (id: string) => {
    if (!agree) { setStatus("Отметьте согласие на обработку персональных данных ниже."); onNeedAgree(); return; }
    setBusy(id);
    try {
      const r = await api<{ url: string }>("auth/social/" + id, { agree, mode });
      location.assign(r.url);
    } catch (e) {
      setStatus(e instanceof ApiError ? e.message : "Сервис входа сейчас недоступен.");
      setBusy("");
    }
  };
  if (!enabled.length && !error) return null;
  return (
    <div className="mb-6 flex flex-col gap-3">
      {error && <Alert tone="warn">{error}</Alert>}
      {enabled.length > 0 && (
        <>
          <div className="flex flex-wrap gap-2">
            {enabled.map(([id, label]) => <Button key={id} variant="secondary" className="flex-1" loading={busy === id} onClick={() => void start(id)}>{label}</Button>)}
          </div>
          {status && <p role="status" className="text-sm text-muted">{status}</p>}
          <div className="flex items-center gap-3 text-sm text-muted"><span className="h-px flex-1 bg-line" />или по почте<span className="h-px flex-1 bg-line" /></div>
        </>
      )}
    </div>
  );
}

export function Login() {
  const { me, ready, setMe, meta } = useSession();
  const navigate = useNavigate();
  const after = useAfterLogin();
  const [params] = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [needCode, setNeedCode] = useState(false);
  const [agree, setAgree] = useState(false);
  const [busy, setBusy] = useState(false);
  const form = useFieldErrors();
  const codeRef = useRef<HTMLInputElement>(null);
  const hasSocial = PROVIDERS.some(([id]) => meta?.social_login?.[id]);

  /* Перенаправление только для тех, кто пришёл уже с входом. После отправки формы маршрут выбирает useAfterLogin. */
  const submitted = useRef(false);
  useEffect(() => { if (ready && me && !submitted.current) navigate(me.role === "admin" ? "/admin" : "/me", { replace: true }); }, [ready, me, navigate]);

  const submit = async () => {
    form.clear();
    setBusy(true);
    submitted.current = true;
    try {
      const r = await api<{ me: Me }>("auth/login", { email, password, code });
      setMe(r.me);
      after(r.me);
    } catch (e) {
      const err = e as ApiError;
      if (err.need === "totp" && !needCode) {
        setNeedCode(true);
        setBusy(false);
        requestAnimationFrame(() => codeRef.current?.focus());
        return;
      }
      form.take(err);
      setBusy(false);
    }
  };

  return (
    <Shell title="Вход в кабинет" lead={<>Нет аккаунта? <Link className="text-link" to="/register">Зарегистрироваться</Link></>}>
      {params.get("why") === "docs" && <Alert className="mb-5" tone="info">Войдите, чтобы составить черновик документа. Он сохранится в вашем кабинете.</Alert>}
      {params.get("confirm") === "bad" && <Alert className="mb-5" tone="bad">Ссылка из письма устарела или уже использована. Войдите, и мы отправим новую.</Alert>}
      <SocialButtons mode="login" agree={agree} onNeedAgree={() => document.getElementById("agree")?.focus()} />
      <form noValidate className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <TextField id="email" type="email" label="Почта" autoComplete="email" inputMode="email" spellCheck={false} autoCapitalize="off" value={email} error={form.errors.email} onChange={(e) => { setEmail(e.target.value); form.clearField("email"); }} />
        <PasswordField id="password" label="Пароль" autoComplete="current-password" value={password} error={form.errors.password} onChange={(e) => { setPassword(e.target.value); form.clearField("password"); }} />
        {needCode && (
          <TextField ref={codeRef} id="code" label="Код из приложения" hint="Шесть цифр из Яндекс Ключа, Google Authenticator или другого приложения." inputMode="numeric" autoComplete="one-time-code" maxLength={8} className="max-w-[200px]" value={code} error={form.errors.code} onChange={(e) => { setCode(e.target.value); form.clearField("code"); }} />
        )}
        {hasSocial && <Consent checked={agree} onChange={setAgree} />}
        {form.general && <Alert tone="bad">{form.general}</Alert>}
        <Button type="submit" size="lg" block loading={busy} loadingLabel="Входим…">Войти</Button>
        <Link className="text-link w-fit text-base" to="/forgot">Забыли пароль?</Link>
      </form>
    </Shell>
  );
}

export function Register() {
  const { me, ready, refresh } = useSession();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [agree, setAgree] = useState(false);
  const [busy, setBusy] = useState(false);
  const form = useFieldErrors();
  const submitted = useRef(false);
  useEffect(() => { if (ready && me && !submitted.current) navigate("/me", { replace: true }); }, [ready, me, navigate]);

  const submit = async () => {
    form.clear();
    setBusy(true);
    submitted.current = true;
    try {
      await api("auth/register", { email, password, name, agree });
      await refresh();
      const back = store.get("after");
      store.set("after", null);
      navigate(back && back.startsWith("/dokumenty") ? back : "/me");
    } catch (e) {
      form.take(e);
      setBusy(false);
    }
  };

  return (
    <Shell title="Регистрация" lead={<>Уже есть аккаунт? <Link className="text-link" to="/login">Войти</Link></>}>
      {params.get("why") === "plus" && <Alert className="mb-5" tone="info">Подписка привязывается к кабинету. После регистрации вернём вас к оплате, заказ и ответы сохранятся.</Alert>}
      <SocialButtons mode="register" agree={agree} onNeedAgree={() => document.getElementById("agree")?.focus()} />
      <form noValidate className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <TextField id="name" label="Как к вам обращаться" autoComplete="given-name" value={name} error={form.errors.name} onChange={(e) => { setName(e.target.value); form.clearField("name"); }} />
        <TextField id="email" type="email" label="Почта" hint="Пришлём ссылку для подтверждения." autoComplete="email" inputMode="email" spellCheck={false} autoCapitalize="off" value={email} error={form.errors.email} onChange={(e) => { setEmail(e.target.value); form.clearField("email"); }} />
        <PasswordField id="password" label="Пароль" hint="От 8 символов, буквы и цифры." autoComplete="new-password" value={password} error={form.errors.password} onChange={(e) => { setPassword(e.target.value); form.clearField("password"); }} />
        <Consent checked={agree} error={form.errors.agree} onChange={(v) => { setAgree(v); form.clearField("agree"); }} />
        {form.general && <Alert tone="bad">{form.general}</Alert>}
        <Button type="submit" size="lg" block loading={busy} loadingLabel="Создаём аккаунт…">Зарегистрироваться</Button>
      </form>
    </Shell>
  );
}

export function Forgot() {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const form = useFieldErrors();
  const submit = async () => {
    form.clear();
    setBusy(true);
    try {
      await api("auth/forgot", { email });
      setSent(true);
    } catch (e) {
      form.take(e);
    }
    setBusy(false);
  };
  if (sent) {
    return (
      <Shell title="Проверьте почту" lead={`Если адрес ${email} зарегистрирован, мы отправили на него ссылку. Она действует 2 часа. Письма нет? Загляните в папку «Спам».`}>
        <ButtonLink to="/login" variant="secondary">Ко входу</ButtonLink>
      </Shell>
    );
  }
  return (
    <Shell title="Восстановление пароля" lead="Пришлём ссылку, по которой можно задать новый пароль.">
      <form noValidate className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <TextField id="email" type="email" label="Почта, указанная при регистрации" autoComplete="email" inputMode="email" spellCheck={false} autoCapitalize="off" value={email} error={form.errors.email} onChange={(e) => { setEmail(e.target.value); form.clearField("email"); }} />
        {form.general && <Alert tone="bad">{form.general}</Alert>}
        <Button type="submit" size="lg" block loading={busy} loadingLabel="Отправляем…">Отправить ссылку</Button>
        <Link className="text-link w-fit text-base" to="/login">Вернуться ко входу</Link>
      </form>
    </Shell>
  );
}

export function Reset() {
  const [params] = useSearchParams();
  const { refresh } = useSession();
  const after = useAfterLogin();
  const navigate = useNavigate();
  const toast = useToast();
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [expired, setExpired] = useState("");
  const form = useFieldErrors();
  const submit = async () => {
    form.clear();
    setBusy(true);
    try {
      const r = await api<{ login?: boolean }>("auth/reset", { token: params.get("t") ?? "", password });
      if (r.login) { toast("Пароль изменён. Войдите с кодом из приложения."); navigate("/login"); return; }
      const meta = await refresh();
      toast("Пароль изменён.");
      if (meta?.me) after(meta.me);
    } catch (e) {
      const err = e as ApiError;
      if (err.status === 410) setExpired(err.message);
      else form.take(err);
      setBusy(false);
    }
  };
  if (expired) {
    return <Shell title="Новый пароль"><Alert tone="bad" action={<ButtonLink to="/forgot" size="sm" variant="secondary">Запросить новую ссылку</ButtonLink>}>{expired}</Alert></Shell>;
  }
  return (
    <Shell title="Новый пароль" lead="После смены пароля выйдем из аккаунта на всех других устройствах.">
      <form noValidate className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <PasswordField id="password" label="Новый пароль" hint="От 8 символов, буквы и цифры." autoComplete="new-password" value={password} error={form.errors.password} onChange={(e) => { setPassword(e.target.value); form.clearField("password"); }} />
        {form.general && <Alert tone="bad">{form.general}</Alert>}
        <Button type="submit" size="lg" block loading={busy} loadingLabel="Сохраняем…">Сохранить пароль</Button>
      </form>
    </Shell>
  );
}

export function ConfirmEmail({ me }: { me: Me }) {
  const { refresh, logout } = useSession();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const resend = async () => {
    setBusy(true);
    try {
      const r = await api<{ already?: boolean }>("auth/resend", {});
      toast(r.already ? "Почта уже подтверждена." : "Письмо отправлено.");
      if (r.already) await refresh();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "Письмо не отправилось. Попробуйте позже.", { tone: "bad" });
    }
    setBusy(false);
  };
  return (
    <Shell title="Подтвердите почту">
      <MailCheck className="mb-3 size-10 text-brand-deep" aria-hidden="true" />
      <p className="text-muted">Мы отправили письмо на <b className="font-semibold text-ink">{me.email}</b>. Откройте ссылку из письма, она действует 48 часов. Если письма нет, проверьте папку «Спам».</p>
      <div className="mt-5 flex flex-col gap-2">
        <Button onClick={() => void refresh()} block>Почта подтверждена, проверить</Button>
        <Button variant="secondary" block loading={busy} loadingLabel="Отправляем…" onClick={() => void resend()}>Отправить письмо ещё раз</Button>
        <Button variant="ghost" block onClick={() => void logout()}>Выйти</Button>
      </div>
    </Shell>
  );
}
