import clsx from "clsx";
import { Check, Download, Lock, Pencil, Printer } from "lucide-react";
import { useEffect, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { AnalysisView, hasAnalysis } from "@/components/AnalysisView";
import { PayDialog } from "@/components/PayDialog";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Alert, Badge, Crumbs, LoadError, PageSkeleton, useToast } from "@/components/ui/kit";
import { api, ApiError } from "@/lib/api";
import { plural, rub } from "@/lib/format";
import { useBottomBar } from "@/lib/hooks";
import { usePage } from "@/lib/page";
import type { OrderData, PlusInfo } from "@/lib/types";

const STATUS: Record<string, { label: string; tone: "ok" | "warn" | "bad" | "neutral"; why?: string }> = {
  new: { label: "Ожидает оплаты", tone: "warn" },
  pending: { label: "Проверяем оплату", tone: "warn", why: "Страница обновится сама, как только касса подтвердит платёж." },
  paid: { label: "Оплачен", tone: "ok" },
  free: { label: "Готов", tone: "ok" },
  canceled: { label: "Оплата отменена", tone: "bad", why: "Деньги не списаны. Можно оплатить ещё раз." },
  refunded: { label: "Деньги возвращены", tone: "neutral" },
};

const JOURNEY = ["Анкета", "Оплата", "Word"];

function Journey({ paid }: { paid: boolean }) {
  const current = paid ? 2 : 1;
  return (
    <ol className="no-print flex flex-wrap items-center gap-x-2 gap-y-1 text-sm" aria-label="Ход оформления">
      {JOURNEY.map((name, i) => {
        const done = i < current || paid;
        return (
          <li key={name} className="flex items-center gap-2">
            {i > 0 && <span className="h-px w-3 bg-line-strong sm:w-5" aria-hidden="true" />}
            <span className={clsx("flex items-center gap-1.5", done ? "text-ok" : i === current ? "font-semibold text-ink" : "text-muted")} aria-current={i === current ? "step" : undefined}>
              {done && <Check className="size-3.5 stroke-[3]" aria-hidden="true" />}{name}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

export function Order() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const urlToken = params.get("t") ?? "";
  /* Служебные pay и plus в адрес данных не входят: снятие их из адреса не перезагружает заказ. */
  const url = `/dokumenty/zakaz/${id}${urlToken ? `?t=${encodeURIComponent(urlToken)}` : ""}`;
  const toast = useToast();
  const { payload, error, reload } = usePage<OrderData>(url);
  const [paying, setPaying] = useState(false);
  const [payError, setPayError] = useState("");
  const [waited, setWaited] = useState(false);
  const [dialog, setDialog] = useState(params.get("pay") === "1");
  const [activating, setActivating] = useState(params.get("plus") === "1");
  const data = payload?.data;
  const o = data?.order;
  const token = data?.token ?? "";
  useBottomBar(!!o && !o.wiped);

  const dropParams = () => setParams((prev) => { const next = new URLSearchParams(prev); next.delete("pay"); next.delete("plus"); return next; }, { replace: true });
  useEffect(() => { if (params.get("pay") === "1") dropParams(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  /* Вернулись из кассы после оплаты подписки: подтверждение может прийти не сразу, поэтому проверяем несколько раз. */
  const orderId = o?.id;
  const orderPaid = o?.paid;
  useEffect(() => {
    if (!activating || !orderId) return;
    let stop = false;
    let tries = 0;
    const finish = (openDialog: boolean) => { setActivating(false); dropParams(); if (openDialog) setDialog(true); };
    const tick = async () => {
      if (stop) return;
      tries += 1;
      try {
        const info = await api<PlusInfo>("plus");
        if (stop) return;
        const state = info.last_order?.status;
        if (state === "paid") {
          if (!orderPaid && info.subscription?.active) {
            await api(`docs/orders/${orderId}/use-plus`, { t: token });
            toast("Подписка оформлена, документ открыт.");
            reload();
          }
          finish(!orderPaid && !info.subscription?.active);
          return;
        }
        if (state !== "pending") { finish(true); return; }
      } catch { /* повторим */ }
      if (tries >= 20) finish(true);
      else setTimeout(() => void tick(), 3000);
    };
    void tick();
    return () => { stop = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activating, orderId, orderPaid]);

  useEffect(() => {
    if (!o || o.status !== "pending") return;
    let count = 0;
    const timer = setInterval(async () => {
      count += 1;
      try {
        const fresh = await api<{ status: string }>(`docs/orders/${o.id}?check=1&t=${encodeURIComponent(token)}`);
        if (fresh.status !== "pending") { clearInterval(timer); reload(); return; }
      } catch { /* повторим */ }
      if (count >= 40) { clearInterval(timer); setWaited(true); }
    }, 3000);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [o?.id, o?.status, token]);

  if (error) return <LoadError message={error.message} onRetry={reload} />;
  if (!payload) return <PageSkeleton />;
  if (!o) {
    return (
      <div className="mx-auto w-full max-w-[640px] px-4 py-16 sm:px-8">
        <h1 className="text-[32px] leading-tight">Заказ не найден</h1>
        <p className="mt-3 text-muted">Откройте ссылку из письма целиком или войдите в кабинет, если оформляли документ после входа.</p>
        <div className="mt-5 flex flex-wrap gap-2"><ButtonLink to="/login">Войти</ButtonLink><ButtonLink to="/dokumenty" variant="secondary">Каталог документов</ButtonLink></div>
      </div>
    );
  }

  const status = STATUS[o.status] ?? { label: o.status, tone: "neutral" as const };
  const canPay = !o.paid && !o.wiped && ["new", "pending", "canceled"].includes(o.status);
  const editUrl = `/dokumenty/${o.slug}/anketa?order=${o.id}&t=${encodeURIComponent(token)}`;

  const pay = async () => {
    setPaying(true);
    setPayError("");
    try {
      const r = await api<{ paid?: boolean; url?: string }>(`docs/orders/${o.id}/pay`, { t: token });
      if (r.paid) reload();
      else if (r.url) location.href = r.url;
    } catch (e) {
      setPaying(false);
      setPayError(e instanceof ApiError ? e.message : "Оплата сейчас недоступна. Попробуйте ещё раз.");
    }
  };

  const actions = (
    <>
      {o.paid && !o.wiped && (
        <>
          <ButtonLink external to={`/dokumenty/zakaz/${o.id}/docx?t=${encodeURIComponent(token)}`} size="lg" block><Download aria-hidden="true" />Скачать Word</ButtonLink>
          <ButtonLink external to={`/dokumenty/zakaz/${o.id}/pdf?t=${encodeURIComponent(token)}`} variant="secondary" block><Download aria-hidden="true" />Скачать PDF</ButtonLink>
          <Button variant="ghost" block onClick={() => window.print()}><Printer aria-hidden="true" />Распечатать</Button>
        </>
      )}
      {canPay && <Button size="lg" block onClick={() => setDialog(true)}>Перейти к оплате</Button>}
      {o.can_edit && <ButtonLink to={editUrl} variant="secondary" block><Pencil aria-hidden="true" />Изменить ответы</ButtonLink>}
    </>
  );

  return (
    <div className={clsx("mx-auto w-full max-w-[1200px] px-4 pt-6 sm:px-8", canPay ? "pb-28 lg:pb-16" : "pb-16")}>
      <Crumbs items={[{ label: "Документы", to: "/dokumenty" }, { label: o.title, to: `/dokumenty/${o.slug}` }, { label: "Заказ" }]} />
      <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_360px] lg:gap-14">
        <div className="min-w-0">
          <Journey paid={o.paid} />
          {activating && <Alert className="no-print mt-4" tone="info" title="Подключаем подписку">Ждём подтверждение оплаты от кассы. Обычно это несколько секунд.</Alert>}
          <h1 className="no-print mt-3 text-[28px] leading-tight sm:text-[36px]">{o.title}</h1>
          {o.ai_model && !o.wiped && <p className="no-print mt-2 text-sm text-muted">Текст составлен нейросетью ({o.ai_model}) по шаблону юристов и вашим ответам. Проверьте факты, суммы и даты.</p>}
          {o.test && !o.paid && <Alert className="no-print mt-4" tone="warn">Учебная оплата: деньги не списываются.</Alert>}

          {o.wiped ? (
            <div className="mt-6 rounded-[var(--radius-panel)] border border-line bg-surface p-5">
              <p className="font-semibold">Срок хранения документа истёк</p>
              <p className="mt-1 text-muted">Ответы анкеты и текст удалены. Оформите документ заново.</p>
              <ButtonLink to={`/dokumenty/${o.slug}`} size="sm" className="mt-3">Оформить заново</ButtonLink>
            </div>
          ) : (
            <div className="print-sheet relative mt-6 overflow-hidden rounded-[var(--radius-panel)] border border-line bg-surface px-5 py-8 shadow-paper sm:px-12 sm:py-12">
              <div className="paper" dangerouslySetInnerHTML={{ __html: o.preview ?? "" }} />
              {!o.paid && (o.hidden ?? 0) > 0 && (
                <div className="relative mt-3">
                  <div aria-hidden="true" className="flex flex-col gap-3">
                    {Array.from({ length: Math.min(o.hidden ?? 0, 7) }, (_, i) => <span key={i} className="h-3.5 rounded-sm bg-ice" style={{ width: `${96 - ((i * 13) % 28)}%` }} />)}
                  </div>
                  <div className="absolute inset-0 flex flex-col items-center justify-end gap-3 bg-surface/80 pb-1 text-center">
                    <p className="flex items-center gap-2 font-semibold"><Lock className="size-4" aria-hidden="true" />Ещё {o.hidden}&nbsp;{plural(o.hidden ?? 0, "абзац", "абзаца", "абзацев")} откроются после оплаты</p>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        <aside className="no-print flex flex-col gap-6 lg:sticky lg:top-[88px] lg:max-h-[calc(100dvh-104px)] lg:self-start lg:overflow-y-auto lg:pr-1">
          <div className="flex flex-col gap-3 rounded-[var(--radius-panel)] border border-line bg-surface p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              {o.paid ? <p className="text-xl font-bold tracking-tight">Документ готов</p> : <p className="text-[32px] font-bold leading-none tracking-tight tabular-nums">{rub(o.amount)}</p>}
              <Badge tone={status.tone}>{status.label}</Badge>
            </div>
            {status.why && !waited && <p className="text-sm text-muted">{status.why}</p>}
            {waited && <p className="text-sm text-muted">Оплата ещё не подтверждена. Если вы оплатили, обновите страницу через пару минут.</p>}
            <div className="hidden flex-col gap-2 lg:flex">{actions}</div>
            <div className={clsx("flex-col gap-2 lg:hidden", canPay ? "hidden" : "flex")}>{actions}</div>
            {canPay && o.can_edit && <div className="flex lg:hidden"><ButtonLink to={editUrl} variant="secondary" block><Pencil aria-hidden="true" />Изменить ответы</ButtonLink></div>}
            {!o.wiped && <p className="text-sm text-muted">Документ хранится ещё {o.days}&nbsp;{plural(o.days, "день", "дня", "дней")}, затем ответы и текст удаляются.</p>}
          </div>

          {(data.notes.length > 0 || data.notes_locked > 0) && (
            <section aria-labelledby="notes-h">
              <h2 id="notes-h" className="mb-2 text-lg leading-snug tracking-tight">Замечания нейросети</h2>
              {data.notes_locked > 0
                ? <p className="text-base text-muted">{data.notes_locked}&nbsp;{plural(data.notes_locked, "замечание", "замечания", "замечаний")} к вашей ситуации откроются после оплаты.</p>
                : <ul className="flex list-disc flex-col gap-1.5 pl-5 text-base text-muted">{data.notes.map((note, i) => <li key={i}>{note}</li>)}</ul>}
            </section>
          )}
          {hasAnalysis(data.memo) && data.memo && (
            <section aria-labelledby="memo-h">
              <h2 id="memo-h" className="mb-2 text-lg leading-snug tracking-tight">Памятка по вашему делу</h2>
              <AnalysisView analysis={data.memo} />
            </section>
          )}
        </aside>
      </div>

      {canPay && (
        <div className="no-print fixed inset-x-0 bottom-0 z-30 border-t border-line bg-surface/97 px-4 py-2.5 pb-[calc(10px+env(safe-area-inset-bottom))] backdrop-blur-sm lg:hidden">
          <Button size="lg" block onClick={() => setDialog(true)}>Перейти к оплате · {rub(o.amount)}</Button>
        </div>
      )}
      {canPay && (
        <PayDialog open={dialog} onClose={() => setDialog(false)}
          back={`/dokumenty/zakaz/${o.id}?${token ? `t=${encodeURIComponent(token)}&` : ""}plus=1`}
          afterAuth={`/dokumenty/zakaz/${o.id}?${token ? `t=${encodeURIComponent(token)}&` : ""}pay=1`}
          doc={{
            title: o.title, amount: o.amount, isPackage: o.is_package, keepDays: Math.max(o.days, 1), paying, error: payError, onPay: () => void pay(),
            onUsePlus: async () => { await api(`docs/orders/${o.id}/use-plus`, { t: token }); setDialog(false); toast("Документ оформлен по подписке."); reload(); },
          }} />
      )}
    </div>
  );
}
