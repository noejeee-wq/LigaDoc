import clsx from "clsx";
import { Archive, BellRing, FileText, Infinity as InfinityIcon, Package, Pencil, ReceiptText, Sparkles, X, type LucideIcon } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "@/lib/api";
import { dateOnly, plural, rub, store } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { PlusInfo } from "@/lib/types";
import { Button } from "./ui/Button";
import { Alert, Badge, Skeleton } from "./ui/kit";

const CHOICE = "plus-year";

function Feature({ icon: Icon, children }: { icon: LucideIcon; children: ReactNode }) {
  return (
    <li className="flex items-start gap-2.5 text-sm">
      <Icon className="mt-0.5 size-[18px] shrink-0 text-muted" aria-hidden="true" />
      <span>{children}</span>
    </li>
  );
}

function BigPrice({ value, children }: { value: string; children: ReactNode }) {
  return (
    <div className="mt-4 flex min-h-12 items-center gap-3">
      <span className="text-[38px] font-bold leading-none tracking-tight whitespace-nowrap tabular-nums">{value}</span>
      <span className="text-sm leading-snug text-muted">{children}</span>
    </div>
  );
}

type Props = {
  open: boolean;
  onClose: () => void;
  /* Документ, ради которого открыто окно. Без него (из кабинета) показывается только подписка. */
  doc?: { title: string; amount: number; isPackage: boolean; keepDays: number; paying: boolean; error: string; onPay: () => void; onUsePlus: () => Promise<void> };
  /* Куда вернуться из кассы после оплаты подписки и куда после регистрации. */
  back: string;
  afterAuth?: string;
};

/* Окно выбора оплаты по референсу: заголовок антиквой, переключатель периода, две карточки, главная кнопка у подписки. */
export function PayDialog({ open, onClose, doc, back, afterAuth }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const navigate = useNavigate();
  const { me } = useSession();
  const [info, setInfo] = useState<PlusInfo | null>(null);
  const [failed, setFailed] = useState(false);
  const [year, setYear] = useState(() => store.get(CHOICE) === "1");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    setFailed(false);
    setError("");
    api<PlusInfo>("plus").then(setInfo).catch(() => setFailed(true));
  }, [open, me]);

  const plan = info?.plan;
  const sub = info?.subscription;
  const noun = doc?.isPackage ? "пакет" : "документ";
  const canUse = !!doc && !!sub?.active;
  /* Годовая оплата есть, только если сервер прислал её цену. */
  const yearly = year && !!plan?.year;
  const perMonth = plan ? (yearly ? plan.year_per_month ?? plan.month : plan.month) : 0;
  const total = plan ? (yearly ? plan.year ?? plan.month : plan.month) : 0;
  /* Настоящий расчёт для этого документа: сколько таких покупок в месяц дороже подписки. */
  const breakEven = doc && plan ? Math.floor(perMonth / doc.amount) + 1 : 0;

  const subscribe = async () => {
    store.set(CHOICE, yearly ? "1" : null);
    if (!me) {
      store.set("after", afterAuth ?? back);
      navigate("/register?why=plus");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const r = await api<{ url: string }>("plus/checkout", { period: yearly ? "year" : "month", back });
      location.href = r.url;
    } catch (e) {
      setBusy(false);
      setError(e instanceof ApiError ? e.message : "Оформить подписку сейчас не получилось. Попробуйте ещё раз.");
    }
  };

  const usePlus = async () => {
    if (!doc) return;
    setBusy(true);
    setError("");
    try {
      await doc.onUsePlus();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Не получилось оформить документ. Попробуйте ещё раз.");
    }
    setBusy(false);
  };

  return (
    <dialog ref={ref} onClose={onClose} onClick={(e) => { if (e.target === ref.current) onClose(); }} aria-labelledby="pay-title"
      className={clsx("m-auto max-h-[calc(100dvh-16px)] w-[calc(100%-16px)] overflow-y-auto overscroll-contain rounded-[20px] bg-surface p-0 text-ink shadow-float backdrop:bg-backdrop", doc ? "max-w-[820px]" : "max-w-[460px]")}>
      <div className="relative px-4 pt-8 pb-6 sm:px-10 sm:pt-10 sm:pb-8">
        <button type="button" aria-label="Закрыть окно оплаты" onClick={onClose}
          className="absolute top-3 right-3 flex size-10 items-center justify-center rounded-lg text-muted transition-colors hover:bg-ice hover:text-ink">
          <X className="size-5" aria-hidden="true" />
        </button>

        <h2 id="pay-title" className="mx-auto max-w-[560px] px-8 text-center font-serif text-[32px] font-bold leading-[1.1] tracking-[-0.01em] sm:text-[44px]">
          {doc ? `Как оплатить ${noun}` : "Подписка Лига Плюс"}
        </h2>
        <p className="mx-auto mt-3 max-w-[560px] text-center text-muted">
          {doc ? `${doc.title}. Текст собран: после оплаты откроются Word и памятка.` : "Документы и пакеты из каталога без ограничения по числу."}
        </p>

        {!canUse && !!plan?.year && (
          <div className="mt-5 flex justify-center">
            <button type="button" role="switch" aria-checked={year} onClick={() => setYear((v) => !v)} className="group flex min-h-11 items-center gap-2.5 rounded-lg px-2 text-sm">
              <span className={clsx("relative h-6 w-10 rounded-full transition-colors duration-150", year ? "bg-accent" : "bg-line-strong")}>
                <span className={clsx("absolute top-0.5 size-5 rounded-full bg-white shadow-control transition-[left] duration-150", year ? "left-[18px]" : "left-0.5")} />
              </span>
              <span className="text-muted group-hover:text-ink">Подписка за год · <b className="font-semibold text-brand-deep">скидка {info?.year_discount}%</b></span>
            </button>
          </div>
        )}

        <div className={clsx("mt-5 grid gap-4", doc && "sm:grid-cols-2")}>
          {doc && (
            <section aria-labelledby="pay-once" className="flex flex-col rounded-[16px] border border-line-strong p-5">
              <h3 id="pay-once" className="text-[22px] leading-tight">Только этот {noun}</h3>
              <p className="mt-1 text-sm text-muted">Разовая покупка без подписки.</p>
              <BigPrice value={rub(doc.amount)}>один раз</BigPrice>
              <Button variant="secondary" size="lg" block className="mt-4" loading={doc.paying} loadingLabel="Переходим…" disabled={busy} onClick={doc.onPay}>Оплатить {rub(doc.amount)}</Button>
              <ul className="mt-5 flex flex-col gap-2.5">
                <Feature icon={FileText}>Word и памятка со сроками и пошлиной</Feature>
                <Feature icon={Pencil}>Исправление ответов без доплаты</Feature>
                <Feature icon={Archive}>Хранение {doc.keepDays}&nbsp;{plural(doc.keepDays, "день", "дня", "дней")}</Feature>
                <Feature icon={ReceiptText}>Чек на почту</Feature>
              </ul>
            </section>
          )}

          <section aria-labelledby="pay-plus" className="flex flex-col rounded-[16px] border border-line bg-page p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 id="pay-plus" className="text-[22px] leading-tight">Лига Плюс</h3>
              {sub?.active ? <Badge tone="ok">Активна</Badge> : doc && plan && (
                <Badge tone="brand">{breakEven <= 1 ? "Выгоднее уже сейчас" : `Выгоднее с ${breakEven} ${doc.isPackage ? "пакетов" : "документов"}`}</Badge>
              )}
            </div>
            {!info && !failed && <div role="status" aria-label="Загружаем подписку" className="mt-3 flex flex-col gap-3"><Skeleton className="h-5 w-2/3" /><Skeleton className="h-12 w-1/2" /><Skeleton className="h-13" /><Skeleton className="h-24" /></div>}
            {failed && <Alert className="mt-3" tone="info">Подписка сейчас не загрузилась. Документ можно оплатить разово.</Alert>}

            {info && canUse && sub && (
              <>
                <p className="mt-1 text-sm text-muted">{doc?.isPackage ? "Пакет" : "Документ"} входит в вашу подписку, доплаты нет.</p>
                <BigPrice value="0 ₽">по подписке</BigPrice>
                <Button size="lg" block className="mt-4" loading={busy} loadingLabel="Оформляем…" disabled={doc?.paying} onClick={() => void usePlus()}>Получить по подписке</Button>
                <ul className="mt-5 flex flex-col gap-2.5">
                  <Feature icon={InfinityIcon}>Документы и пакеты без ограничения по числу</Feature>
                  <Feature icon={BellRing}>Подписка действует до {dateOnly(sub.until)}</Feature>
                </ul>
              </>
            )}

            {info && plan && !canUse && (
              <>
                <p className="mt-1 text-sm text-muted">{sub?.active ? `Оплаченный срок добавится к текущему: подписка действует до ${dateOnly(sub.until)}` : "Сколько угодно документов на оплаченный срок."}</p>
                <BigPrice value={rub(perMonth)}>{yearly ? <>в месяц,<br />{rub(total)} за год</> : "в месяц"}</BigPrice>
                <Button size="lg" block className="mt-4" loading={busy} loadingLabel="Переходим…" disabled={doc?.paying} onClick={() => void subscribe()}>{sub?.active ? "Продлить" : "Оформить"} за {rub(total)}</Button>
                <ul className="mt-5 flex flex-col gap-2.5">
                  {doc && <Feature icon={FileText}>Этот {noun} войдёт в подписку</Feature>}
                  <Feature icon={InfinityIcon}>Документы без ограничения по числу</Feature>
                  <Feature icon={Package}>Пакеты тоже входят</Feature>
                  <Feature icon={Archive}>Документы хранятся, пока действует подписка</Feature>
                  <Feature icon={Sparkles}>До {info.ai_daily} черновиков с нейросетью в день</Feature>
                  <Feature icon={BellRing}>Сама не продлевается, напомним за 3 дня</Feature>
                </ul>
              </>
            )}
          </section>
        </div>

        {(error || doc?.error) && <Alert className="mt-4" tone="bad">{error || doc?.error}</Alert>}

        <p className="mx-auto mt-5 max-w-[560px] text-center text-sm text-muted">
          {!me && !canUse && "Для подписки нужен кабинет: регистрация займёт минуту. "}
          Карта не сохраняется, автоматических списаний нет. Оплачивая, вы принимаете условия <a className="text-link" href="/dokumenty/oferta" target="_blank" rel="noopener">договора-оферты</a>, там же порядок возврата.
        </p>
      </div>
    </dialog>
  );
}
