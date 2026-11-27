import clsx from "clsx";
import { Check, Download, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams, useParams } from "react-router-dom";
import { AnalysisView, hasAnalysis } from "@/components/AnalysisView";
import { Button, ButtonLink } from "@/components/ui/Button";
import { CheckField, ComboField, TextArea, TextField } from "@/components/ui/Field";
import { Alert, Crumbs, Disclosure, LoadError, PageSkeleton, useToast } from "@/components/ui/kit";
import { api, ApiError } from "@/lib/api";
import { rub, store } from "@/lib/format";
import { useElapsed, useFieldErrors } from "@/lib/hooks";
import { usePage, useCurrentUrl } from "@/lib/page";
import type { AiFormData, AiResultData } from "@/lib/types";

const KEY = "aidraft:client";
const EXAMPLES = ["Претензия о возврате денег", "Договор оказания услуг", "Исковое заявление", "Жалоба"];

function Waiting({ seconds, text }: { seconds: number; text: string }) {
  return <Alert tone="info" title={text}>Обычно это 30–90 секунд. Не закрывайте страницу. Прошло {seconds}&nbsp;с.</Alert>;
}

export function AiForm() {
  const url = useCurrentUrl();
  const { payload, error, reload } = usePage<AiFormData>(url);
  if (error) return <LoadError message={error.message} onRetry={reload} />;
  if (!payload) return <PageSkeleton rows={3} />;
  return <AiFormBody key={url} data={payload.data} />;
}

function AiFormBody({ data }: { data: AiFormData }) {
  const navigate = useNavigate();
  const [, setParams] = useSearchParams();
  const saved = useMemo(() => { try { return JSON.parse(store.get(KEY) || "null") as { title?: string; facts?: string } | null; } catch { return null; } }, []);
  const [title, setTitle] = useState(data.base?.title || data.title || saved?.title || "");
  const [facts, setFacts] = useState(data.facts || saved?.facts || "");
  const [fio, setFio] = useState("");
  const [address, setAddress] = useState("");
  const [phone, setPhone] = useState("");
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const seconds = useElapsed(busy);
  const form = useFieldErrors();
  const { enabled, remaining, limit, model } = data.status;
  const blocked = data.signed_in && !enabled;

  useEffect(() => { store.set(KEY, JSON.stringify({ title, facts })); }, [title, facts]);

  const text = facts.trim();
  const marks = [
    { label: "Вид документа указан", on: title.trim().length >= 4 },
    { label: "Ситуация описана подробно, от 150 знаков", on: text.length >= 150 },
    { label: "Есть даты и суммы", on: /\d{1,2}[.\s]\d{1,2}|\d{4}|\d[\d\s]*(руб|₽|р\.)|\d{3,}/i.test(text) },
  ];

  const submit = async () => {
    if (!data.signed_in) {
      store.set("after", location.pathname + location.search);
      navigate("/login?why=docs");
      return;
    }
    if (blocked) return;
    form.clear();
    setBusy(true);
    try {
      const r = await api<{ url: string }>("ai-docs/draft", {
        mode: "client", title: title.trim(), facts: text, base: data.base?.slug ?? null, consent, person: { fio, address, phone },
      });
      store.set(KEY, null);
      navigate(r.url);
    } catch (e) {
      form.take(e);
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto w-full max-w-[1200px] px-4 pt-6 pb-16 sm:px-8">
      <Crumbs items={[{ label: "Документы", to: "/dokumenty" }, { label: "Составить с нейросетью" }]} />
      <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_340px] lg:gap-14">
        <div className="min-w-0">
          <h1 className="text-[30px] leading-[1.12] sm:text-[42px]">Составить документ с нейросетью</h1>
          <p className="mt-3 max-w-[640px] text-lg leading-relaxed text-muted">Опишите задачу, нейросеть подготовит черновик с учётом обстоятельств. Его можно поправить и скачать в Word.</p>

          {blocked && (
            <Alert className="mt-5" tone="warn" title="Нейросеть сейчас выключена" action={<ButtonLink to="/dokumenty" size="sm" variant="secondary">Открыть каталог</ButtonLink>}>
              {data.is_admin ? <>Включите её в <Link className="text-link" to="/admin/ai">настройках панели</Link>. </> : ""}Готовые анкеты работают без неё: подойдёт документ из каталога.
            </Alert>
          )}
          {!data.signed_in && <Alert className="mt-5" tone="info">Для черновика нужен вход: он сохранится в кабинете на {data.keep_days}&nbsp;дней. Введённый текст не потеряется.</Alert>}

          <form noValidate className="mt-6 flex flex-col gap-6" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
            {data.base && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-control)] bg-ice px-4 py-3">
                <p className="min-w-0 text-base"><span className="text-muted">За основу возьмём: </span><b className="font-semibold">{data.base.title}</b></p>
                <Button size="sm" variant="ghost" onClick={() => setParams({})}><X aria-hidden="true" />Без образца</Button>
              </div>
            )}
            <div className="flex flex-col gap-2">
              <ComboField id="ai-title" label="Какой документ нужен" required maxLength={200} value={title} options={data.titles} error={form.errors.title}
                hint="Выберите из каталога или напишите своё название: претензия соседу за испорченный забор, заявление в школу, жалоба на застройщика."
                emptyText="В каталоге такого нет. Оставьте своё название: нейросеть составит документ по нему."
                onChange={(next) => { setTitle(next); form.clearField("title"); }} />
              <div className="flex flex-wrap gap-1.5" aria-label="Примеры документов">
                {EXAMPLES.map((example) => (
                  <button key={example} type="button" onClick={() => { setTitle(example); form.clearField("title"); }}
                    className={clsx("min-h-9 rounded-lg border px-3 text-sm font-medium transition-colors pointer-coarse:min-h-11", title === example ? "border-brand/40 bg-ice text-brand-deep" : "border-line-strong bg-surface hover:bg-ice")}>{example}</button>
                ))}
              </div>
            </div>
            <div className="flex flex-col gap-1">
              <TextArea id="ai-facts" label="Опишите ситуацию" required rows={9} maxLength={data.max_facts} value={facts} error={form.errors.facts}
                hint="Кто вы и кто другая сторона, что случилось и когда, о каких суммах речь, какие документы есть, чего хотите добиться. Номера паспорта, карт и телефонов мы скроем до отправки."
                onChange={(e) => { setFacts(e.target.value); form.clearField("facts"); }} />
              <p className="self-end text-sm text-muted tabular-nums">{facts.length} / {data.max_facts}</p>
            </div>
            <div className="border-t border-line">
              <Disclosure title="Ваши данные для шапки документа">
                <p className="mb-4 text-sm text-muted">Необязательно. Нейросеть их не видит: сайт подставит их в готовый текст сам.</p>
                <div className="flex flex-col gap-4">
                  <TextField id="ai-fio" label="Фамилия, имя, отчество" maxLength={160} autoComplete="name" value={fio} onChange={(e) => setFio(e.target.value)} />
                  <TextField id="ai-address" label="Адрес" maxLength={300} autoComplete="street-address" value={address} onChange={(e) => setAddress(e.target.value)} />
                  <TextField id="ai-phone" label="Телефон" type="tel" maxLength={40} autoComplete="tel" value={phone} onChange={(e) => setPhone(e.target.value)} />
                </div>
              </Disclosure>
            </div>
            <div data-f="consent">
              <CheckField id="ai-consent" checked={consent} error={form.errors.consent} label={`Даю согласие на передачу описания ситуации сервису нейросети${model ? ` (${model})` : ""} для составления черновика`}
                onChange={(e) => { setConsent(e.target.checked); form.clearField("consent"); }} />
            </div>
            {form.general && (
              <Alert tone="bad" action={/подтверд/i.test(form.general) ? <ButtonLink to="/me" size="sm" variant="secondary">Подтвердить почту</ButtonLink> : undefined}>{form.general}</Alert>
            )}
            {busy && seconds >= 2 && <Waiting seconds={seconds} text="Нейросеть пишет документ" />}
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <Button type="submit" size="lg" loading={busy} loadingLabel="Составляем…" aria-disabled={blocked || undefined}>{data.signed_in ? "Составить черновик" : "Войти и составить"}</Button>
              {data.signed_in && enabled && <p className="text-sm text-muted">Сегодня можно составить ещё {remaining} из {limit}.</p>}
            </div>
          </form>
          <p className="mt-6 max-w-[640px] text-sm text-muted">Это черновик, а не юридическая консультация. Нейросеть может ошибаться в нормах и сроках: проверьте документ или покажите его юристу перед подачей. Другой способ: <Link className="text-link" to="/dokumenty">заполнить готовую анкету</Link>.</p>
        </div>

        <aside className="lg:sticky lg:top-[88px] lg:self-start" aria-labelledby="ready-h">
          <h2 id="ready-h" className="text-lg leading-snug tracking-tight">Чем точнее описание, тем лучше черновик</h2>
          <ul className="mt-3 flex flex-col gap-2.5">
            {marks.map((mark) => (
              <li key={mark.label} className={clsx("flex items-start gap-2.5 text-base", mark.on ? "text-ink" : "text-muted")}>
                <span className={clsx("mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-md", mark.on ? "bg-ok-soft text-ok" : "bg-ice text-transparent")}>
                  <Check className="size-3.5 stroke-[3]" aria-label={mark.on ? "Готово" : undefined} aria-hidden={!mark.on} />
                </span>
                {mark.label}
              </li>
            ))}
          </ul>
          <p className="mt-4 border-t border-line pt-4 text-sm text-muted">Дальше черновик можно прочитать, попросить нейросеть поправить его и скачать в Word. Даты, суммы и требования проверьте перед отправкой.</p>
        </aside>
      </div>
    </div>
  );
}

export function AiResult() {
  const { id = "" } = useParams();
  const { payload, error, reload } = usePage<AiResultData>(`/dokumenty/ii/${id}`);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const seconds = useElapsed(busy);
  const form = useFieldErrors();
  const toast = useToast();
  if (error) return <LoadError message={error.message} onRetry={reload} />;
  if (!payload) return <PageSkeleton />;
  const { draft: d, base, usage } = payload.data;

  if (d.wiped || d.status !== "ok") {
    return (
      <div className="mx-auto w-full max-w-[720px] px-4 py-10 sm:px-8">
        <Crumbs items={[{ label: "Документы", to: "/dokumenty" }, { label: "Составить с нейросетью", to: "/dokumenty/ii" }, { label: d.title }]} />
        <h1 className="text-[30px] leading-tight">{d.title}</h1>
        <Alert className="mt-4" tone={d.wiped ? "info" : "bad"}>{d.wiped ? "Срок хранения черновика истёк, текст удалён." : d.error}</Alert>
        <ButtonLink to="/dokumenty/ii" className="mt-4">Составить новый</ButtonLink>
      </div>
    );
  }

  const revise = async () => {
    form.clear();
    setBusy(true);
    try {
      await api(`ai-docs/${d.id}/revise`, { note: note.trim() });
      setNote("");
      toast("Черновик обновлён.");
      reload();
    } catch (e) {
      form.take(e as ApiError);
    }
    setBusy(false);
  };

  return (
    <div className="mx-auto w-full max-w-[1200px] px-4 pt-6 pb-16 sm:px-8">
      <Crumbs items={[{ label: "Документы", to: "/dokumenty" }, { label: "Составить с нейросетью", to: "/dokumenty/ii" }, { label: d.title }]} />
      <h1 className="text-[28px] leading-tight sm:text-[36px]">{d.title}</h1>
      <p className="no-print mt-2 text-sm text-muted">Составлено: {d.model}{d.seconds ? `, ${Math.round(d.seconds)} с` : ""}{d.revisions ? `, исправлений: ${d.revisions}` : ""}. Хранится до {d.expires}.</p>

      <div className="mt-6 grid gap-8 lg:grid-cols-[minmax(0,1fr)_360px] lg:gap-14">
        <section aria-label="Предпросмотр документа" className="min-w-0">
          <div className="print-sheet rounded-[var(--radius-panel)] border border-line bg-surface px-5 py-8 shadow-paper sm:px-12 sm:py-12">
            <div className="paper" dangerouslySetInnerHTML={{ __html: d.preview }} />
          </div>
        </section>
        <aside className="no-print flex flex-col gap-7 lg:sticky lg:top-[88px] lg:max-h-[calc(100dvh-104px)] lg:self-start lg:overflow-y-auto lg:pr-1">
          <div className="flex flex-col gap-2">
            <ButtonLink external to={`${d.url}/docx`} size="lg" block><Download aria-hidden="true" />Скачать Word</ButtonLink>
            <ButtonLink to="/dokumenty/ii" variant="secondary" block>Новый документ</ButtonLink>
          </div>
          <form noValidate className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); void revise(); }}>
            <TextArea id="ai-note" label="Что поменять в черновике" rows={4} maxLength={2000} value={note} error={form.errors.note} hint="Например: добавьте требование о возврате денег или уточните дату договора."
              onChange={(e) => { setNote(e.target.value); form.clearField("note"); }} />
            {form.general && <Alert tone="bad">{form.general}</Alert>}
            {busy && seconds >= 2 && <Waiting seconds={seconds} text="Переписываем черновик" />}
            <Button type="submit" variant="secondary" loading={busy} loadingLabel="Переписываем…" className="self-start">Исправить</Button>
            <p className="text-sm text-muted">Исправление расходует одну попытку. Сегодня осталось {usage.remaining} из {usage.limit}.</p>
          </form>
          {d.notes.length > 0 && (
            <section aria-labelledby="ai-notes-h">
              <h2 id="ai-notes-h" className="mb-2 text-lg leading-snug tracking-tight">Памятка нейросети</h2>
              <ul className="flex list-disc flex-col gap-1.5 pl-5 text-base text-muted">{d.notes.map((x, i) => <li key={i}>{x}</li>)}</ul>
            </section>
          )}
          <Alert tone="warn" title="Перед использованием">Проверьте факты, суммы, даты и ссылки на законы. Нейросеть может ошибаться.</Alert>
          {base && (
            <section aria-labelledby="ai-base-h">
              <h2 id="ai-base-h" className="text-lg leading-snug tracking-tight">Памятка по образцу «{base.title}»</h2>
              <p className="mt-1 mb-2 text-sm text-muted">Проверена юристами, в отличие от советов нейросети.</p>
              {hasAnalysis(base.analysis) && <AnalysisView analysis={base.analysis} />}
              <Link className="text-link mt-3 inline-block text-base" to={`/dokumenty/${base.slug}`}>Анкета по этому образцу, {rub(base.price)}</Link>
            </section>
          )}
        </aside>
      </div>
    </div>
  );
}
