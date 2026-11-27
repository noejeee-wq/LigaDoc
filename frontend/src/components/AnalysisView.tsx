import clsx from "clsx";
import { CalendarClock } from "lucide-react";
import { plural } from "@/lib/format";
import type { Analysis } from "@/lib/types";
import { Disclosure } from "./ui/kit";

const days = (n: number) => `${n} ${plural(n, "день", "дня", "дней")}`;

export function hasAnalysis(a: Analysis | null | undefined) {
  return !!a && !!(a.steps.length || a.collect.length || a.deadlines.length || a.where || a.court || a.duty || a.tips.length);
}

function Deadlines({ items }: { items: Analysis["deadlines"] }) {
  return (
    <ul className="flex flex-col gap-3">
      {items.map((d, i) => (
        <li key={i} className="flex gap-2.5">
          <CalendarClock className="mt-0.5 size-[18px] shrink-0 text-muted" aria-hidden="true" />
          <div className="min-w-0 text-base">
            <p className="font-medium text-ink">{d.label}</p>
            <p className="text-muted">
              {d.date ? <b className="font-semibold text-ink">{d.date}</b> : d.span}
              {d.left != null && <span className={clsx("ml-1.5", d.left < 0 ? "font-semibold text-danger" : "")}>{d.left < 0 ? `прошло ${days(-d.left)}` : `осталось ${days(d.left)}`}</span>}
            </p>
            {d.note && <p className="mt-0.5 text-sm text-muted">{d.note}</p>}
          </div>
        </li>
      ))}
    </ul>
  );
}

const list = "flex flex-col gap-1.5 pl-5";

/* Памятка: сроки и пошлина открыты сразу, остальное раскрывается по запросу. */
export function AnalysisView({ analysis }: { analysis: Analysis }) {
  const a = analysis;
  return (
    <div className="border-t border-line">
      {a.deadlines.length > 0 && <Disclosure title="Сроки" defaultOpen><Deadlines items={a.deadlines} /></Disclosure>}
      {a.duty && <Disclosure title="Госпошлина" defaultOpen><p>{a.duty.text}</p></Disclosure>}
      {(a.where || a.court) && <Disclosure title="Куда подавать"><div className="flex flex-col gap-2">{a.where && <p>{a.where}</p>}{a.court && <p>{a.court}</p>}</div></Disclosure>}
      {a.steps.length > 0 && <Disclosure title="Что делать по шагам"><ol className={clsx(list, "list-decimal")}>{a.steps.map((s, i) => <li key={i}>{s}</li>)}</ol></Disclosure>}
      {a.collect.length > 0 && <Disclosure title="Какие документы собрать"><ul className={clsx(list, "list-disc")}>{a.collect.map((s, i) => <li key={i}>{s}</li>)}</ul></Disclosure>}
      {a.tips.length > 0 && <Disclosure title="На что обратить внимание"><ul className={clsx(list, "list-disc")}>{a.tips.map((s, i) => <li key={i}>{s}</li>)}</ul></Disclosure>}
    </div>
  );
}
