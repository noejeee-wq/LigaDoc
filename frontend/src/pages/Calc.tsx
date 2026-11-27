import { ArrowRight, Plus, Trash2 } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { Button, ButtonLink } from "@/components/ui/Button";
import { SelectField, TextField } from "@/components/ui/Field";
import { Alert, Crumbs, LoadError, PageSkeleton } from "@/components/ui/kit";
import { api, ApiError } from "@/lib/api";
import { usePage } from "@/lib/page";
import { NotFound } from "./Simple";

type CalcData = { slug: string; name?: string; title?: string; html?: string; docs?: { to: string; label: string }; items?: { slug: string; name: string; desc: string }[] };

const money = (v: number) => v.toLocaleString("ru-RU", { minimumFractionDigits: v % 1 ? 2 : 0, maximumFractionDigits: 2 }).replace(/ | /g, " ") + " ₽";
const dmy = (iso: string) => iso.split("-").reverse().join(".");

function Result({ value, label, children }: { value: string; label: string; children?: ReactNode }) {
  return (
    <div className="mt-6 rounded-[var(--radius-panel)] border border-line bg-side p-5" role="status">
      <p className="text-sm text-muted">{label}</p>
      <p className="mt-1 font-display text-[36px] leading-none font-semibold tabular-nums">{value}</p>
      {children}
    </div>
  );
}

function useCalc<T>(kind: string) {
  const [result, setResult] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (e: FormEvent, payload: unknown) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try { setResult(await api<T>(`calc/${kind}`, payload)); }
    catch (err) { setResult(null); setError(err instanceof ApiError ? err.message : "Не удалось посчитать. Попробуйте ещё раз."); }
    finally { setBusy(false); }
  };
  return { result, error, busy, run };
}

const Notes = ({ items }: { items: string[] }) => <ul className="mt-3 flex flex-col gap-1.5 text-sm text-muted">{items.map((n) => <li key={n}>{n}</li>)}</ul>;

function DutyCalc() {
  const [kind, setKind] = useState("property");
  const [amount, setAmount] = useState("");
  const { result, error, busy, run } = useCalc<{ sum: number; note: string }>("duty");
  const needsAmount = kind === "property" || kind === "order" || kind === "consumer";
  return (
    <form onSubmit={(e) => run(e, { kind, amount })} className="flex max-w-[560px] flex-col gap-4">
      <SelectField id="c-kind" label="Что требуете" value={kind} onChange={(e) => setKind(e.target.value)} options={[
        { value: "property", label: "Имущественный иск (долг, ущерб)" }, { value: "order", label: "Судебный приказ" }, { value: "consumer", label: "Иск потребителя" },
        { value: "nonproperty", label: "Неимущественное требование" }, { value: "divorce", label: "Расторжение брака" }]} />
      {needsAmount && <TextField id="c-amount" label="Цена иска" inputMode="decimal" suffix="₽" placeholder="150 000" value={amount} onChange={(e) => setAmount(e.target.value)} required />}
      <div><Button type="submit" loading={busy}>Рассчитать</Button></div>
      {error && <Alert tone="bad">{error}</Alert>}
      {result && <Result value={money(result.sum)} label="Госпошлина"><Notes items={[result.note]} /></Result>}
    </form>
  );
}

function PenaltyCalc() {
  const [mode, setMode] = useState("contract");
  const [f, setF] = useState({ amount: "", from: "", to: "", rate: "0.1", cap: "" });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((p) => ({ ...p, [k]: e.target.value }));
  const { result, error, busy, run } = useCalc<{ days: number; rate: number; raw: number; limit: number | null; sum: number; notes: string[] }>("penalty");
  return (
    <form onSubmit={(e) => run(e, { mode, ...f })} className="flex max-w-[560px] flex-col gap-4">
      <SelectField id="c-mode" label="Основание" value={mode} onChange={(e) => setMode(e.target.value)} options={[
        { value: "contract", label: "По договору: процент за день" }, { value: "consumer", label: "Товар или услуга: 0,5% в день" }]} />
      <TextField id="c-amount" label={mode === "consumer" ? "Цена товара или услуги" : "Сумма, с которой считается неустойка"} inputMode="decimal" suffix="₽" value={f.amount} onChange={set("amount")} required />
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField id="c-from" type="date" label="Первый день просрочки" value={f.from} onChange={set("from")} required />
        <TextField id="c-to" type="date" label="Последний день просрочки" value={f.to} onChange={set("to")} required />
      </div>
      {mode === "contract" && (
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField id="c-rate" label="Процент в день" inputMode="decimal" suffix="%" value={f.rate} onChange={set("rate")} required />
          <TextField id="c-cap" label="Предел неустойки" hint="Если в договоре есть, % от суммы" inputMode="decimal" suffix="%" value={f.cap} onChange={set("cap")} />
        </div>
      )}
      <div><Button type="submit" loading={busy}>Рассчитать</Button></div>
      {error && <Alert tone="bad">{error}</Alert>}
      {result && (
        <Result value={money(result.sum)} label={`Неустойка за ${result.days} дн. при ${String(result.rate).replace(".", ",")}% в день`}>
          <Notes items={result.notes} />
        </Result>
      )}
    </form>
  );
}

type Row = { from: string; to: string; debt: number; rate: number; days: number; year_days: number; sum: number };

function InterestCalc() {
  const [f, setF] = useState({ amount: "", from: "", to: "" });
  const [pays, setPays] = useState<{ date: string; sum: string }[]>([]);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((p) => ({ ...p, [k]: e.target.value }));
  const { result, error, busy, run } = useCalc<{ sum: number; days: number; rows: Row[]; notes: string[] }>("interest");
  return (
    <form onSubmit={(e) => run(e, { ...f, payments: pays })} className="flex max-w-[640px] flex-col gap-4">
      <TextField id="c-amount" label="Сумма долга" inputMode="decimal" suffix="₽" placeholder="300 000" value={f.amount} onChange={set("amount")} required />
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField id="c-from" type="date" label="Первый день просрочки" value={f.from} onChange={set("from")} required />
        <TextField id="c-to" type="date" label="Последний день (оплата или сегодня)" value={f.to} onChange={set("to")} required />
      </div>
      {pays.map((p, i) => (
        <div key={i} className="grid grid-cols-[1fr_1fr_auto] items-end gap-3">
          <TextField id={`p-d${i}`} type="date" label={i === 0 ? "Дата частичной оплаты" : undefined} aria-label="Дата оплаты" value={p.date} onChange={(e) => setPays((a) => a.map((x, j) => (j === i ? { ...x, date: e.target.value } : x)))} />
          <TextField id={`p-s${i}`} label={i === 0 ? "Сумма" : undefined} aria-label="Сумма оплаты" inputMode="decimal" suffix="₽" value={p.sum} onChange={(e) => setPays((a) => a.map((x, j) => (j === i ? { ...x, sum: e.target.value } : x)))} />
          <Button type="button" variant="ghost" size="icon" aria-label="Убрать оплату" onClick={() => setPays((a) => a.filter((_, j) => j !== i))}><Trash2 aria-hidden="true" /></Button>
        </div>
      ))}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" loading={busy}>Рассчитать</Button>
        {pays.length < 20 && <Button type="button" variant="secondary" onClick={() => setPays((a) => [...a, { date: "", sum: "" }])}><Plus aria-hidden="true" />Частичная оплата</Button>}
      </div>
      {error && <Alert tone="bad">{error}</Alert>}
      {result && (
        <Result value={money(result.sum)} label={`Проценты по ст. 395 ГК РФ за ${result.days} дн.`}>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[520px] border-collapse text-sm">
              <thead><tr className="text-left text-muted"><th className="py-1.5 pr-3 font-normal">Период</th><th className="pr-3 font-normal">Долг</th><th className="pr-3 font-normal">Ставка</th><th className="pr-3 font-normal">Дней</th><th className="text-right font-normal">Проценты</th></tr></thead>
              <tbody>{result.rows.map((r) => (
                <tr key={r.from} className="border-t border-line tabular-nums"><td className="py-1.5 pr-3">{dmy(r.from)} – {dmy(r.to)}</td><td className="pr-3">{money(r.debt)}</td><td className="pr-3">{String(r.rate).replace(".", ",")}%</td><td className="pr-3">{r.days}/{r.year_days}</td><td className="text-right">{money(r.sum)}</td></tr>
              ))}</tbody>
            </table>
          </div>
          <Notes items={result.notes} />
        </Result>
      )}
    </form>
  );
}

const FORMS: Record<string, () => ReactNode> = { gosposhlina: DutyCalc, neustoyka: PenaltyCalc, "procenty-395": InterestCalc };

export function Calc() {
  const { slug } = useParams();
  const { pathname } = useLocation();
  const { payload, error, reload } = usePage<CalcData>(pathname, true);
  if (error) return <LoadError message={error.message} onRetry={reload} />;
  if (!payload) return <PageSkeleton rows={4} />;
  if (payload.status === 404) return <NotFound />;
  const d = payload.data;
  if (!slug || !d?.slug) {
    return (
      <div className="mx-auto w-full max-w-[1200px] px-4 pt-6 pb-16 sm:px-8">
        <Crumbs items={[{ label: "Главная", to: "/" }, { label: "Калькуляторы" }]} />
        <h1 className="text-[32px] leading-tight sm:text-[40px]">Калькуляторы для споров и документов</h1>
        <p className="mt-3 max-w-[560px] text-lg text-muted">Бесплатно и без регистрации. Расчёт можно приложить к претензии или иску.</p>
        <ul className="mt-8 grid gap-3 sm:grid-cols-3">
          {d?.items?.map((c) => (
            <li key={c.slug}>
              <Link to={`/kalkulyatory/${c.slug}`} className="flex h-full flex-col gap-2 rounded-[var(--radius-panel)] border border-line bg-surface p-5 transition-colors hover:border-line-hover">
                <span className="font-display text-xl font-semibold">{c.name}</span>
                <span className="text-[15px] text-muted">{c.desc}</span>
                <span className="mt-auto inline-flex items-center gap-1.5 pt-2 text-sm font-medium text-accent">Открыть<ArrowRight className="size-4" aria-hidden="true" /></span>
              </Link>
            </li>
          ))}
        </ul>
      </div>
    );
  }
  const Form = FORMS[slug];
  return (
    <div className="mx-auto w-full max-w-[1200px] px-4 pt-6 pb-16 sm:px-8">
      <Crumbs items={[{ label: "Главная", to: "/" }, { label: "Калькуляторы", to: "/kalkulyatory" }, { label: d.name ?? "" }]} />
      <h1 className="max-w-[760px] text-[30px] leading-tight sm:text-[38px]">{d.title}</h1>
      <div className="mt-8 grid gap-12 lg:grid-cols-[minmax(0,1fr)_minmax(0,0.9fr)]">
        <div>{Form && <Form />}
          {d.docs && <ButtonLink to={d.docs.to} variant="secondary" className="mt-8">{d.docs.label}<ArrowRight aria-hidden="true" /></ButtonLink>}
        </div>
        <div className="prose-page" dangerouslySetInnerHTML={{ __html: d.html ?? "" }} />
      </div>
    </div>
  );
}
