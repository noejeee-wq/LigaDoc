import clsx from "clsx";
import { AlertCircle, ArrowLeft, Check, CheckCircle2, ChevronDown, Lightbulb, Pencil } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { AnalysisView, hasAnalysis } from "@/components/AnalysisView";
import { Button } from "@/components/ui/Button";
import { CheckField, SelectField, TextArea, TextField } from "@/components/ui/Field";
import { Alert, Crumbs, LoadError, PageSkeleton, useToast } from "@/components/ui/kit";
import { api, ApiError } from "@/lib/api";
import { allDrafts, removeDraft, saveDraft } from "@/lib/drafts";
import { formatMoney, plural, rub } from "@/lib/format";
import { useBottomBar, useElapsed } from "@/lib/hooks";
import { usePage, useTitle } from "@/lib/page";
import { useSession } from "@/lib/session";
import type { Analysis, Answers, CheckResult, DocFull, DocPageData, FieldDef, Remark } from "@/lib/types";
import { NotFound } from "./Simple";

const PERSON_SUBS: Record<string, { sub: string; label: string; type: string; placeholder?: string; autoComplete?: string }> = {
  reg: { sub: "reg_address", label: "Адрес регистрации", type: "text", placeholder: "Город, улица, дом, квартира" },
  phone: { sub: "phone", label: "Телефон", type: "tel", placeholder: "+7 900 000-00-00" },
  email: { sub: "email", label: "Почта", type: "email" },
  passport: { sub: "passport", label: "Паспорт: серия и номер", type: "text", placeholder: "0000 000000" },
  passport_issued: { sub: "passport_issued", label: "Кем и когда выдан паспорт", type: "text" },
  birth: { sub: "birth_date", label: "Дата рождения", type: "date" },
};

type Step = { title: string; fields: FieldDef[] };

/* Шаги берутся из разделов анкеты. Короткая анкета без разделов остаётся одним шагом. */
function buildSteps(fields: FieldDef[]): Step[] {
  const steps: Step[] = [];
  for (const field of fields) {
    if (field.section || !steps.length) steps.push({ title: field.section ?? "", fields: [field] });
    else steps[steps.length - 1].fields.push(field);
  }
  if (steps.length === 1 && fields.length > 6) {
    const people = fields.filter((f) => f.type === "person");
    const rest = fields.filter((f) => f.type !== "person");
    if (people.length && rest.length) return [{ title: "Стороны", fields: people }, { title: "Подробности", fields: rest }];
  }
  return steps.map((step, i) => ({ ...step, title: step.title || (i === 0 && step.fields.some((f) => f.type === "person") ? "Стороны" : i === 0 ? "Общие сведения" : "Подробности") }));
}

function initialValues(doc: DocFull): Answers {
  const out: Answers = {};
  for (const f of doc.fields) {
    if (f.type === "select") {
      const fallback = typeof f.default === "string" && f.options?.includes(f.default) ? f.default : f.options?.[0];
      if (fallback) out[f.key] = fallback;
    } else if (f.type === "check") {
      if (f.default) out[f.key] = true;
    } else if (f.type === "date" && f.default === "today") {
      out[f.key] = new Date().toISOString().slice(0, 10);
    } else if (typeof f.default === "string" && f.default && !f.default.startsWith("=") && f.default !== "today" && f.type !== "date") {
      out[f.key] = f.default;
    }
  }
  return out;
}

const personName = (value: unknown) => (value && typeof value === "object" ? String((value as Record<string, string>).name ?? "").trim() : "");

function isFilled(field: FieldDef, values: Answers) {
  const value = values[field.key];
  if (field.type === "person") return !!personName(value);
  if (field.type === "check") return !!value;
  return !!String(value ?? "").trim();
}

function displayValue(field: FieldDef, values: Answers) {
  const value = values[field.key];
  if (field.type === "person") return personName(value);
  if (field.type === "check") return value ? "Да" : "";
  if (field.type === "date" && typeof value === "string" && value) return new Date(value + "T00:00:00").toLocaleDateString("ru-RU");
  if (field.type === "money" && typeof value === "string" && value) return formatMoney(value) + " ₽";
  return String(value ?? "");
}

function RemarkNote({ remark, onApply, onDismiss }: { remark: Remark; onApply?: () => void; onDismiss?: () => void }) {
  const tone = remark.level === "error" ? "bg-danger-soft text-ink" : remark.level === "warn" ? "bg-warn-soft text-ink" : "bg-ice text-ink";
  const Icon = remark.level === "tip" ? Lightbulb : AlertCircle;
  return (
    <div className={clsx("rounded-lg px-3 py-2 text-sm", tone)}>
      <p className="flex items-start gap-2"><Icon className="mt-0.5 size-4 shrink-0" aria-hidden="true" /><span>{remark.text}</span></p>
      {remark.suggest && (
        <div className="mt-2 border-t border-current/15 pt-2">
          <p className="font-semibold">Можно написать так</p>
          <p className="mt-0.5">{remark.suggest}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            <Button size="sm" variant="secondary" onClick={onApply}>Вставить текст</Button>
            <Button size="sm" variant="ghost" onClick={onDismiss}>Оставить свой</Button>
          </div>
        </div>
      )}
    </div>
  );
}

type FieldProps = {
  field: FieldDef;
  values: Answers;
  errors: Record<string, string>;
  remarks: Remark[];
  onChange: (key: string, value: Answers[string]) => void;
  onApply: (remark: Remark) => void;
  onDismiss: (remark: Remark) => void;
};

function QuestionField({ field, values, errors, remarks, onChange, onApply, onDismiss }: FieldProps) {
  const id = `f-${field.key}`;
  const type = field.type ?? "text";
  const error = errors[field.key];
  const value = values[field.key];
  const text = typeof value === "string" ? value : "";
  const own = remarks.filter((r) => r.field === field.key);
  const notes = own.length > 0 && (
    <div className="flex flex-col gap-2">
      {own.map((r, i) => <RemarkNote key={i} remark={r} onApply={() => onApply(r)} onDismiss={() => onDismiss(r)} />)}
    </div>
  );

  if (type === "person") {
    const person = (value && typeof value === "object" ? value : {}) as Record<string, string>;
    const setSub = (sub: string, next: string) => {
      const updated = { ...person, [sub]: next };
      if (!next) delete updated[sub];
      onChange(field.key, updated);
    };
    return (
      <fieldset data-f={field.key} className="flex min-w-0 flex-col gap-4 rounded-[var(--radius-panel)] border border-line bg-page/60 p-4 sm:p-5">
        <legend className="-ml-1 px-1 text-base font-bold">{field.label}</legend>
        {field.hint && <p className="-mt-2 text-sm text-muted">{field.hint}</p>}
        <TextField id={`${id}-name`} label="Фамилия, имя, отчество" required={field.required} autoComplete="off" maxLength={200} error={error}
          placeholder={field.placeholder || "Иванов Иван Иванович"} value={person.name ?? ""} onChange={(e) => setSub("name", e.target.value)} />
        {(field.with ?? []).filter((s) => PERSON_SUBS[s]).map((s) => {
          const sub = PERSON_SUBS[s];
          return <TextField key={s} id={`${id}-${sub.sub}`} label={sub.label} type={sub.type} placeholder={sub.placeholder} maxLength={300} autoComplete="off" value={person[sub.sub] ?? ""} onChange={(e) => setSub(sub.sub, e.target.value)} />;
        })}
        {notes}
      </fieldset>
    );
  }

  return (
    <div data-f={field.key} className="flex flex-col gap-2">
      {type === "check" ? (
        <CheckField id={id} label={field.label} hint={field.hint} error={error} checked={!!value} onChange={(e) => onChange(field.key, e.target.checked)} />
      ) : type === "textarea" ? (
        <TextArea id={id} label={field.label} required={field.required} hint={field.hint} error={error} rows={4} maxLength={4000} placeholder={field.placeholder} value={text} onChange={(e) => onChange(field.key, e.target.value)} />
      ) : type === "select" ? (
        <SelectField id={id} label={field.label} required={field.required} hint={field.hint} error={error} value={text} onChange={(e) => onChange(field.key, e.target.value)}
          options={(field.options ?? []).map((o) => ({ value: o, label: o }))} />
      ) : type === "date" ? (
        <TextField id={id} type="date" label={field.label} required={field.required} hint={field.hint} error={error} value={text} className="max-w-[220px]" onChange={(e) => onChange(field.key, e.target.value)} />
      ) : type === "money" ? (
        <TextField id={id} type="text" inputMode="decimal" label={field.label} required={field.required} hint={field.hint} error={error} maxLength={20} placeholder={field.placeholder || "0"} suffix="₽" value={text} className="max-w-[260px]"
          onChange={(e) => onChange(field.key, e.target.value)} onBlur={(e) => { if (e.target.value) onChange(field.key, formatMoney(e.target.value)); }} />
      ) : (
        <TextField id={id} type="text" label={field.label} required={field.required} hint={field.hint} error={error} maxLength={400} placeholder={field.placeholder} value={text} onChange={(e) => onChange(field.key, e.target.value)} />
      )}
      {notes}
    </div>
  );
}

/* Сумма в запрос уходит без пробелов: сервер считает её числом. */
function payload(values: Answers, doc: DocFull): Answers {
  const out: Answers = {};
  for (const f of doc.fields) {
    const v = values[f.key];
    if (v === undefined || v === "" || v === false) continue;
    if (f.type === "money" && typeof v === "string") { out[f.key] = v.replace(/[\s ]/g, "").replace(",", "."); continue; }
    if (f.type === "person" && typeof v === "object") {
      if (Object.keys(v).length) out[f.key] = v;
      continue;
    }
    out[f.key] = typeof v === "string" ? v.trim() : v;
  }
  return out;
}

export function Questionnaire() {
  const { slug = "" } = useParams();
  const { payload: page, error, reload } = usePage<DocPageData>(`/dokumenty/${slug}`, true);
  if (error) return <LoadError message={error.message} onRetry={reload} />;
  if (!page) return <PageSkeleton rows={4} />;
  if (page.status === 404 || !page.data?.doc) return <NotFound />;
  return <Wizard key={page.data.doc.slug} data={page.data} />;
}

function Wizard({ data }: { data: DocPageData }) {
  const { doc } = data;
  useTitle(`Анкета: ${doc.title}`);
  useBottomBar(true);
  const toast = useToast();
  const navigate = useNavigate();
  const { me } = useSession();
  const [params, setParams] = useSearchParams();
  const order = params.get("order");
  const token = params.get("t") ?? "";
  const steps = useMemo(() => buildSteps(doc.fields), [doc.fields]);
  const reviewIndex = steps.length;
  const step = Math.min(Math.max(Number(params.get("step") ?? 0) || 0, 0), reviewIndex);
  const [values, setValues] = useState<Answers>(() => {
    const draft = order ? undefined : allDrafts()[doc.slug];
    return { ...initialValues(doc), ...(draft?.values ?? {}) };
  });
  const [restored] = useState(() => !order && !!allDrafts()[doc.slug]);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [general, setGeneral] = useState("");
  const [email, setEmail] = useState(data.email);
  const [agree, setAgree] = useState(false);
  const [promoCode, setPromoCode] = useState("");
  const [promo, setPromo] = useState<{ code: string; discount: number; amount: number } | null>(null);
  const [promoError, setPromoError] = useState("");
  const [promoBusy, setPromoBusy] = useState(false);
  const payPrice = promo ? promo.amount : doc.price;
  const applyPromo = async () => {
    setPromoBusy(true);
    setPromoError("");
    try { setPromo(await api(`docs/promo`, { code: promoCode, slug: doc.slug, email: email.trim() })); }
    catch (e) { setPromo(null); setPromoError(e instanceof ApiError ? e.message : "Не удалось проверить код. Попробуйте ещё раз."); }
    finally { setPromoBusy(false); }
  };
  const [consent, setConsent] = useState(false);
  const [analysis, setAnalysis] = useState<Analysis>(data.analysis);
  const [check, setCheck] = useState<{ state: "idle" | "busy" | "done" | "failed"; result?: CheckResult; note?: string }>({ state: "idle" });
  const [remarks, setRemarks] = useState<Remark[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [orderLoaded, setOrderLoaded] = useState(!order);
  const [saved, setSaved] = useState(restored);
  const [touched, setTouched] = useState(false);
  const elapsed = useElapsed(submitting);
  const checkedSig = useRef<string | null>(null);
  const top = useRef<HTMLHeadingElement>(null);

  const sent = useMemo(() => payload(values, doc), [values, doc]);
  const signature = useMemo(() => JSON.stringify(sent), [sent]);

  useEffect(() => {
    if (!order) return;
    api<{ values?: Answers }>(`docs/orders/${order}?t=${encodeURIComponent(token)}`)
      .then((o) => { setValues((prev) => ({ ...prev, ...(o.values ?? {}) })); setOrderLoaded(true); })
      .catch((e: ApiError) => { setGeneral(e.message); setOrderLoaded(true); });
  }, [order, token]);

  /* Памятка пересчитывается по ходу заполнения. */
  useEffect(() => {
    const timer = setTimeout(() => {
      api<Analysis>(`docs/item/${doc.slug}/analysis`, { values: sent }).then(setAnalysis).catch(() => { /* памятка подождёт */ });
    }, 500);
    return () => clearTimeout(timer);
  }, [signature, doc.slug]); // eslint-disable-line react-hooks/exhaustive-deps

  const update = useCallback((key: string, value: Answers[string]) => {
    setValues((prev) => {
      const next = { ...prev, [key]: value };
      if (!order) { saveDraft(doc.slug, doc.title, next); setSaved(true); }
      setTouched(true);
      return next;
    });
    setErrors((prev) => { if (!prev[key]) return prev; const copy = { ...prev }; delete copy[key]; return copy; });
    setRemarks((prev) => prev.filter((r) => r.field !== key));
  }, [doc.slug, doc.title, order]);

  const missing = useCallback((fields: FieldDef[]) => fields.filter((f) => f.required && !isFilled(f, values)), [values]);

  const goTo = useCallback((index: number) => {
    setParams((prev) => { const next = new URLSearchParams(prev); if (index) next.set("step", String(index)); else next.delete("step"); return next; });
    requestAnimationFrame(() => {
      window.scrollTo({ top: 0, behavior: "instant" });
      top.current?.focus({ preventScroll: true });
    });
  }, [setParams]);

  const focusFirstInvalid = (keys: string[]) => {
    requestAnimationFrame(() => {
      const box = document.querySelector<HTMLElement>(`[data-f="${CSS.escape(keys[0])}"]`);
      box?.querySelector<HTMLElement>("input,textarea,select")?.focus();
    });
  };

  const next = () => {
    const bad = missing(steps[step].fields);
    if (bad.length) {
      setErrors((prev) => ({ ...prev, ...Object.fromEntries(bad.map((f) => [f.key, "Заполните это поле."])) }));
      focusFirstInvalid(bad.map((f) => f.key));
      return;
    }
    goTo(step + 1);
  };

  /* На шаге проверки ответы сверяются сами. Замечания не мешают идти дальше, решает человек. */
  const runCheck = useCallback(async () => {
    if (checkedSig.current === signature) return;
    checkedSig.current = signature;
    setCheck({ state: "busy" });
    try {
      const result = await api<CheckResult>(`docs/item/${doc.slug}/check`, { values: sent });
      setRemarks(result.remarks);
      setCheck({ state: "done", result });
    } catch (e) {
      setCheck({ state: "failed", note: e instanceof ApiError ? e.message : "" });
    }
  }, [doc.slug, sent, signature]);

  const isReview = step === reviewIndex;
  const allMissing = useMemo(() => missing(doc.fields), [missing, doc.fields]);
  useEffect(() => {
    if (isReview && orderLoaded && !allMissing.length) void runCheck();
  }, [isReview, orderLoaded, allMissing.length, runCheck]);

  const stepOfField = (key: string) => steps.findIndex((s) => s.fields.some((f) => f.key === key));

  const submit = async (goToPayment: boolean) => {
    setGeneral("");
    const local: Record<string, string> = {};
    allMissing.forEach((f) => { local[f.key] = "Заполните это поле."; });
    if (!order) {
      if (!email.trim()) local.email = "Укажите почту: на неё придут ссылка на документ и чек.";
      if (!agree) local.agree = "Примите условия договора-оферты: без этого документ не оформить.";
      if (!consent) local.consent = "Дайте согласие на обработку данных: без него документ не составить.";
    }
    if (Object.keys(local).length) {
      setErrors((prev) => ({ ...prev, ...local }));
      if (allMissing.length) { setGeneral(`Осталось заполнить: ${allMissing.map((f) => f.label).join(", ")}.`); return; }
      focusFirstInvalid(Object.keys(local));
      return;
    }
    setSubmitting(true);
    setPreviewing(!goToPayment);
    try {
      if (order) {
        await api(`docs/orders/${order}/values`, { t: token, values: sent });
        navigate(`/dokumenty/zakaz/${order}?t=${encodeURIComponent(token)}`);
        return;
      }
      const r = await api<{ url: string }>(`docs/item/${doc.slug}/order`, { values: sent, email: email.trim(), agree: agree && consent, promo: promo?.code });
      removeDraft(doc.slug);
      navigate(goToPayment && payPrice > 0 ? `${r.url}&pay=1` : r.url);
    } catch (e) {
      setSubmitting(false);
      const err = e instanceof ApiError ? e : new ApiError("Не получилось отправить ответы. Попробуйте ещё раз.");
      setErrors((prev) => ({ ...prev, ...err.fields }));
      const keys = Object.keys(err.fields);
      const inStep = keys.map(stepOfField).find((i) => i >= 0);
      if (inStep !== undefined) goTo(inStep);
      else if (keys.length) focusFirstInvalid(keys);
      else setGeneral(err.message);
    }
  };

  const reset = () => {
    const before = values;
    const fresh = initialValues(doc);
    setValues(fresh);
    removeDraft(doc.slug);
    setSaved(false);
    setErrors({});
    setRemarks([]);
    goTo(0);
    toast("Ответы очищены.", { action: { label: "Вернуть", run: () => { setValues(before); saveDraft(doc.slug, doc.title, before); } } });
  };

  const applyRemark = (remark: Remark) => {
    if (!remark.field || !remark.suggest) return;
    const key = remark.field;
    update(key, remark.suggest);
    document.getElementById(`f-${key}`)?.focus();
  };
  const dismissRemark = (remark: Remark) => setRemarks((prev) => prev.filter((r) => r !== remark));

  const stepDone = (index: number) => !missing(steps[index].fields).length && steps[index].fields.some((f) => isFilled(f, values));
  const filled = doc.fields.filter((f) => isFilled(f, values)).length;
  const required = doc.fields.filter((f) => f.required);
  const percent = Math.round((required.filter((f) => isFilled(f, values)).length / Math.max(required.length, 1)) * 100);
  const noun = doc.is_package ? "пакет" : "документ";
  const submitLabel = order ? "Сохранить исправления" : payPrice > 0 ? `Перейти к оплате · ${rub(payPrice)}` : `Получить ${noun}`;
  const generalRemarks = remarks.filter((r) => !r.field || !doc.fields.some((f) => f.key === r.field));
  const fieldRemarks = remarks.filter((r) => !generalRemarks.includes(r));
  const stepTitle = isReview ? (order ? "Проверка ответов" : "Проверка и почта") : steps[step].title;

  const rail = (
    <ol className="flex flex-col gap-0.5">
      {steps.map((s, i) => {
        const current = i === step;
        const done = stepDone(i);
        return (
          <li key={i}>
            <button type="button" aria-current={current ? "step" : undefined} onClick={() => goTo(i)}
              className={clsx("flex min-h-10 w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left text-base leading-snug transition-colors", current ? "bg-ice font-semibold text-brand-deep" : "hover:bg-ice/70")}>
              <span className={clsx("flex size-6 shrink-0 items-center justify-center rounded-md text-sm font-bold tabular-nums", done ? "bg-ok-soft text-ok" : current ? "bg-accent text-on-accent" : "bg-ice text-muted")}>
                {done ? <Check className="size-3.5 stroke-[3]" aria-label="Заполнено" /> : i + 1}
              </span>
              <span className="min-w-0">{s.title}</span>
            </button>
          </li>
        );
      })}
      <li>
        <button type="button" aria-current={isReview ? "step" : undefined} onClick={() => goTo(reviewIndex)}
          className={clsx("flex min-h-10 w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left text-base leading-snug transition-colors", isReview ? "bg-ice font-semibold text-brand-deep" : "hover:bg-ice/70")}>
          <span className={clsx("flex size-6 shrink-0 items-center justify-center rounded-md text-sm font-bold tabular-nums", isReview ? "bg-accent text-on-accent" : "bg-ice text-muted")}>{reviewIndex + 1}</span>
          <span className="min-w-0">{order ? "Проверка ответов" : "Проверка и почта"}</span>
        </button>
      </li>
    </ol>
  );

  return (
    <div className="mx-auto w-full max-w-[1200px] px-4 pt-6 pb-32 sm:px-8 lg:pb-16">
      <Crumbs items={[{ label: "Документы", to: "/dokumenty" }, { label: doc.title, to: `/dokumenty/${doc.slug}` }, { label: "Анкета" }]} />

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px] lg:gap-14">
        <div className="min-w-0">
          <div className="flex flex-col gap-1">
            <p className="text-sm font-medium text-muted">Шаг {step + 1} из {reviewIndex + 1}</p>
            <h1 ref={top} tabIndex={-1} className="text-[28px] leading-tight outline-none sm:text-[36px]">{stepTitle}</h1>
          </div>

          {/* На телефоне шаги свёрнуты: важнее видеть поля. */}
          <details className="mt-3 rounded-[var(--radius-control)] border border-line bg-surface lg:hidden">
            <summary className="flex min-h-11 items-center justify-between gap-3 px-3 text-base font-medium">
              <span>Все шаги анкеты</span><ChevronDown className="chevron size-[18px] text-muted" aria-hidden="true" />
            </summary>
            <div className="border-t border-line p-1.5">{rail}</div>
          </details>

          {restored && step === 0 && !touched && (
            <Alert className="mt-4" tone="info" action={<Button size="sm" variant="secondary" onClick={reset}>Начать заново</Button>}>Вернули ответы, которые вы вводили раньше в этом браузере.</Alert>
          )}
          {order && <Alert className="mt-4" tone="info">Вы исправляете ответы оформленного документа. После сохранения текст соберётся заново, доплата не нужна.</Alert>}

          {!isReview ? (
            <form key={step} noValidate className="mt-6 flex flex-col gap-6" onSubmit={(e) => { e.preventDefault(); next(); }}>
              {steps[step].fields.map((field) => (
                <QuestionField key={field.key} field={field} values={values} errors={errors} remarks={fieldRemarks} onChange={update} onApply={applyRemark} onDismiss={dismissRemark} />
              ))}
              <p className="text-sm text-muted">Необязательные поля можно оставить пустыми: в документе на их месте будет линия, впишете от руки.</p>
              <div className="fixed inset-x-0 bottom-0 z-30 flex items-center gap-2 border-t border-line bg-surface/97 px-4 py-2.5 pb-[calc(10px+env(safe-area-inset-bottom))] backdrop-blur-sm lg:static lg:mt-2 lg:border-0 lg:bg-transparent lg:p-0 lg:backdrop-blur-none">
                {step > 0 && <Button variant="secondary" size="icon" className="!size-11 lg:hidden" aria-label="Предыдущий шаг" onClick={() => goTo(step - 1)}><ArrowLeft aria-hidden="true" /></Button>}
                <Button type="submit" size="lg" className="min-w-0 flex-1 lg:flex-none">{step === reviewIndex - 1 ? "К проверке" : "Далее"}</Button>
                {step > 0 && <Button variant="ghost" size="lg" className="max-lg:hidden" onClick={() => goTo(step - 1)}>Назад</Button>}
              </div>
            </form>
          ) : (
            <div className="mt-6 flex flex-col gap-7">
              {/* Сводка ответов: можно проверить всё и вернуться к любому шагу. */}
              <div className="flex flex-col gap-5">
                {steps.map((s, i) => (
                  <section key={i} aria-label={s.title} className="rounded-[var(--radius-panel)] border border-line bg-surface p-4 sm:p-5">
                    <div className="flex items-center justify-between gap-3">
                      <h2 className="text-lg leading-snug tracking-tight">{s.title}</h2>
                      <Button variant="ghost" size="sm" onClick={() => goTo(i)} aria-label={`Изменить: ${s.title}`}><Pencil aria-hidden="true" />Изменить</Button>
                    </div>
                    <dl className="mt-2 flex flex-col gap-2.5">
                      {s.fields.map((field) => {
                        const shown = displayValue(field, values);
                        const empty = !isFilled(field, values);
                        if (empty && !field.required) return null;
                        return (
                          <div key={field.key} className="grid gap-x-4 gap-y-0.5 sm:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
                            <dt className="text-sm text-muted">{field.label}</dt>
                            <dd className={clsx("min-w-0 text-base break-words", empty && "font-semibold text-danger")}>{empty ? "Не заполнено" : shown}</dd>
                          </div>
                        );
                      })}
                    </dl>
                  </section>
                ))}
              </div>

              <section aria-live="polite" aria-label="Проверка ответов" className="flex flex-col gap-2">
                {check.state === "busy" && <Alert tone="info" title="Проверяем ответы">Обычно это занимает до 30 секунд. Можно не ждать и идти дальше.</Alert>}
                {check.state === "done" && !remarks.length && <Alert tone="ok" title="Замечаний нет">Обязательные поля, даты и суммы выглядят верно.</Alert>}
                {check.state === "done" && remarks.length > 0 && (
                  <Alert tone="warn" title={`${remarks.length} ${plural(remarks.length, "замечание", "замечания", "замечаний")} к ответам`}>Исправьте их или оставьте как есть: решение за вами.</Alert>
                )}
                {check.state === "failed" && <Alert tone="info" title="Проверка сейчас недоступна">{check.note ? check.note + " " : ""}Документ можно посмотреть и без неё.</Alert>}
                {remarks.map((r, i) => {
                  const owner = r.field ? stepOfField(r.field) : -1;
                  return (
                    <div key={i} className="flex flex-col gap-1">
                      <RemarkNote remark={r} onApply={() => applyRemark(r)} onDismiss={() => dismissRemark(r)} />
                      {owner >= 0 && <button type="button" className="text-link w-fit text-sm" onClick={() => goTo(owner)}>Перейти к полю: {steps[owner].title}</button>}
                    </div>
                  );
                })}
              </section>

              <form noValidate className="flex flex-col gap-5" onSubmit={(e) => { e.preventDefault(); void submit(true); }}>
                {!order && (
                  <>
                    <TextField id="f-email" data-f="email" type="email" label={`Куда прислать ${noun}`} required autoComplete="email" inputMode="email" maxLength={200} spellCheck={false}
                      hint={me ? "Почта из вашего кабинета. Пришлём ссылку и чек об оплате." : "Пришлём ссылку и чек об оплате."} error={errors.email} value={email}
                      onChange={(e) => { setEmail(e.target.value); setErrors((p) => ({ ...p, email: "" })); }} />
                    <div data-f="agree">
                      <CheckField id="f-agree" checked={agree} error={errors.agree} onChange={(e) => { setAgree(e.target.checked); setErrors((p) => ({ ...p, agree: "" })); }}
                        label={<>Принимаю условия <a className="text-link" href="/dokumenty/oferta" target="_blank" rel="noopener">договора-оферты</a></>} />
                    </div>
                    {doc.price > 0 && (
                      <details className="rounded-[var(--radius-control)] border border-line bg-surface" open={!!promo || undefined}>
                        <summary className="flex min-h-11 items-center px-3 text-base font-medium">У меня есть промокод</summary>
                        <div className="flex flex-col gap-2 border-t border-line p-3">
                          <div className="flex gap-2">
                            <TextField id="f-promo" className="min-w-0 flex-1" aria-label="Промокод" placeholder="Например, LIGA-AB12-CD34" autoCapitalize="characters" spellCheck={false} maxLength={40}
                              value={promoCode} onChange={(e) => { setPromoCode(e.target.value); setPromo(null); setPromoError(""); }} error={promoError} />
                            <Button type="button" variant="secondary" className="self-start" loading={promoBusy} disabled={!promoCode.trim()} onClick={() => void applyPromo()}>Применить</Button>
                          </div>
                          {promo && <p className="text-sm text-ok" role="status">Скидка {rub(promo.discount)}. К оплате {promo.amount > 0 ? rub(promo.amount) : "ничего: документ бесплатный"}.</p>}
                        </div>
                      </details>
                    )}
                    <div data-f="consent">
                      <CheckField id="f-consent" checked={consent} error={errors.consent} onChange={(e) => { setConsent(e.target.checked); setErrors((p) => ({ ...p, consent: "" })); }}
                        label={<>Даю <a className="text-link" href="/soglasie" target="_blank" rel="noopener">согласие</a> на обработку персональных данных по <a className="text-link" href={data.privacy_url} target="_blank" rel="noopener">политике</a>, в том числе на передачу ответов без личных данных сервису нейросети</>} />
                    </div>
                  </>
                )}
                {general && <Alert tone="bad">{general}</Alert>}
                {submitting && elapsed >= 2 && <Alert tone="info" title="Составляем текст">Обычно до 2 минут. Не закрывайте страницу. Прошло {elapsed}&nbsp;с.</Alert>}
                <div className="fixed inset-x-0 bottom-0 z-30 flex items-center gap-2 border-t border-line bg-surface/97 px-4 py-2.5 pb-[calc(10px+env(safe-area-inset-bottom))] backdrop-blur-sm lg:static lg:border-0 lg:bg-transparent lg:p-0 lg:backdrop-blur-none">
                  <Button variant="secondary" size="icon" className="!size-11 lg:hidden" aria-label="Предыдущий шаг" onClick={() => goTo(step - 1)}><ArrowLeft aria-hidden="true" /></Button>
                  <Button type="submit" size="lg" className="min-w-0 flex-1 lg:flex-none" loading={submitting && !previewing} loadingLabel="Составляем текст…" disabled={submitting}>{submitLabel}</Button>
                  <Button variant="ghost" size="lg" className="max-lg:hidden" onClick={() => goTo(step - 1)}>Назад</Button>
                </div>
                {!order && doc.price > 0 && (
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                    <Button variant="link" size="sm" loading={submitting && previewing} loadingLabel="Составляем текст…" disabled={submitting} onClick={() => void submit(false)}>Сначала посмотреть начало текста</Button>
                    <p className="text-sm text-muted">Чек придёт на почту.</p>
                  </div>
                )}
              </form>
            </div>
          )}

          {hasAnalysis(analysis) && (
            <details className="mt-8 rounded-[var(--radius-control)] border border-line bg-surface lg:hidden">
              <summary className="flex min-h-11 items-center justify-between gap-3 px-3 text-base font-medium">
                <span>Памятка: сроки и пошлина</span><ChevronDown className="chevron size-[18px] text-muted" aria-hidden="true" />
              </summary>
              <div className="border-t border-line px-3"><AnalysisView analysis={analysis} /></div>
            </details>
          )}
        </div>

        <aside className="hidden flex-col gap-6 lg:sticky lg:top-[88px] lg:flex lg:max-h-[calc(100dvh-104px)] lg:self-start lg:overflow-y-auto lg:pr-1" aria-label="Ход заполнения">
          <div>
            <div className="mb-2 flex items-baseline justify-between gap-3 px-2.5 text-sm">
              <span className="font-semibold">Заполнено {percent}%</span>
              {!order && <span className="flex items-center gap-1 text-muted">{saved && <CheckCircle2 className="size-3.5 text-ok" aria-hidden="true" />}{saved ? "Сохранено в браузере" : "Сохранится в браузере"}</span>}
            </div>
            <div className="mx-2.5 mb-3 h-1 overflow-hidden rounded-full bg-line" role="progressbar" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100} aria-label="Заполнено">
              <div className="h-full rounded-full bg-accent transition-[width] duration-300" style={{ width: `${percent}%` }} />
            </div>
            {rail}
            {!order && filled > 0 && <button type="button" onClick={reset} className="mt-2 ml-2.5 text-sm text-muted underline underline-offset-3 transition-colors hover:text-ink">Очистить ответы</button>}
          </div>
          {hasAnalysis(analysis) && (
            <div className="px-2.5">
              <h2 className="mb-2 text-base font-bold tracking-tight">Памятка</h2>
              <AnalysisView analysis={analysis} />
            </div>
          )}
          <p className="px-2.5 text-sm text-muted">Вопрос по анкете? <Link className="text-link" to={`/dokumenty/${doc.slug}`}>Описание {doc.is_package ? "пакета" : "документа"}</Link></p>
        </aside>
      </div>
    </div>
  );
}
