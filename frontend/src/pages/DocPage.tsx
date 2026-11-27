import { CheckCircle2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { AnalysisView, hasAnalysis } from "@/components/AnalysisView";
import { DocRow } from "@/components/catalog";
import { useHelper } from "@/components/Helper";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Crumbs, Disclosure, LoadError, PageSkeleton } from "@/components/ui/kit";
import { allDrafts } from "@/lib/drafts";
import { plural, rub } from "@/lib/format";
import { useBottomBar } from "@/lib/hooks";
import { usePage } from "@/lib/page";
import type { DocPageData } from "@/lib/types";
import { NotFound } from "./Simple";

export function useDocPage() {
  const { slug = "" } = useParams();
  return usePage<DocPageData>(`/dokumenty/${slug}`, true);
}

export function DocPage() {
  const { payload, error, reload } = useDocPage();
  const { hash, search } = useLocation();
  const navigate = useNavigate();
  const helper = useHelper();
  const [hasDraft, setHasDraft] = useState(false);
  useBottomBar(true);
  const slug = payload?.data?.doc?.slug;

  /* Старые ссылки вели на #anketa той же страницы. */
  useEffect(() => { if (hash === "#anketa" && slug) navigate(`/dokumenty/${slug}/anketa${search}`, { replace: true }); }, [hash, search, slug, navigate]);
  useEffect(() => { if (slug) setHasDraft(!!allDrafts()[slug]); }, [slug]);

  if (error) return <LoadError message={error.message} onRetry={reload} />;
  if (!payload) return <PageSkeleton />;
  if (payload.status === 404 || !payload.data?.doc) return <NotFound />;

  const { doc, analysis, package: offer, related } = payload.data;
  const noun = doc.is_package ? "пакет" : "документ";
  const start = `/dokumenty/${doc.slug}/anketa`;
  const cta = hasDraft ? "Продолжить анкету" : "Заполнить анкету";
  const questions = doc.fields.length;

  const priceBox = (
    <div className="rounded-[var(--radius-panel)] border border-line bg-surface p-5 shadow-paper">
      <p className="text-[32px] font-bold leading-none tracking-tight tabular-nums">{rub(doc.price)}</p>
      {offer && offer.saving > 0 && <p className="mt-2 text-sm font-semibold text-ok">Выгоднее на {rub(offer.saving)}, чем по отдельности</p>}
      {offer && (
        <ul className="mt-4 flex flex-col gap-2 border-t border-line pt-4 text-sm">
          {offer.parts.map((part) => (
            <li key={part.slug} className="flex items-baseline justify-between gap-3">
              <Link to={`/dokumenty/${part.slug}`} className="text-link min-w-0">{part.title}</Link>
              <span className="shrink-0 text-muted tabular-nums">{rub(part.price)}</span>
            </li>
          ))}
        </ul>
      )}
      <ButtonLink to={start} size="lg" block className="mt-5 max-lg:hidden">{cta}</ButtonLink>
      <p className="mt-3 text-sm text-muted">Оплата после заполнения анкеты. {questions}&nbsp;{plural(questions, "вопрос", "вопроса", "вопросов")}, ответы сохраняются в этом браузере. Входит в подписку Лига Плюс.</p>
    </div>
  );

  return (
    <div className="mx-auto w-full max-w-[1200px] px-4 pt-6 pb-28 sm:px-8 lg:pb-16">
      <Crumbs items={[{ label: "Документы", to: "/dokumenty" }, { label: doc.category_name, to: `/dokumenty?cat=${doc.category}` }, { label: doc.title }]} />
      <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_360px] lg:gap-14">
        <div className="min-w-0">
          <h1 className="text-[30px] leading-[1.12] sm:text-[42px]">{doc.title}</h1>
          <p className="mt-4 max-w-[640px] text-lg leading-relaxed text-muted">{doc.summary}</p>
          {doc.articles && <p className="mt-2 text-sm text-muted">Основание: {doc.articles}</p>}

          <div className="mt-6 lg:hidden">{priceBox}</div>

          {doc.when_text && (
            <section className="mt-9" aria-labelledby="when-h">
              <h2 id="when-h" className="text-[22px] leading-tight">{doc.is_package ? "Когда пригодится" : "Когда нужен"}</h2>
              <p className="mt-2 max-w-[640px] text-ink">{doc.when_text}</p>
            </section>
          )}

          {doc.need.length > 0 && (
            <section className="mt-9" aria-labelledby="need-h">
              <h2 id="need-h" className="text-[22px] leading-tight">Что держать под рукой</h2>
              <ul className="mt-3 grid gap-2 sm:grid-cols-2">
                {doc.need.map((item) => (
                  <li key={item} className="flex items-start gap-2.5 text-ink">
                    <CheckCircle2 className="mt-0.5 size-[18px] shrink-0 text-muted" aria-hidden="true" /><span>{item}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {hasAnalysis(analysis) && (
            <section className="mt-9" aria-labelledby="memo-h">
              <h2 id="memo-h" className="text-[22px] leading-tight">Памятка</h2>
              <p className="mt-1.5 mb-3 text-sm text-muted">Даты и пошлина пересчитываются по вашим ответам в анкете.</p>
              <AnalysisView analysis={analysis} />
            </section>
          )}

          {doc.faq.length > 0 && (
            <section className="mt-9" aria-labelledby="faq-h">
              <h2 id="faq-h" className="text-[22px] leading-tight">Частые вопросы</h2>
              <div className="mt-3 border-t border-line">{doc.faq.map((item) => <Disclosure key={item.q} title={item.q}><p>{item.a}</p></Disclosure>)}</div>
            </section>
          )}

          <section className="mt-9 rounded-[var(--radius-panel)] bg-ice p-5" aria-labelledby="other-h">
            <h2 id="other-h" className="text-lg leading-snug tracking-tight">Ситуация не совсем такая?</h2>
            <p className="mt-1 max-w-[560px] text-base text-muted">Нейросеть составит черновик на основе этого {doc.is_package ? "пакета" : "документа"} по вашему описанию, а помощник подскажет другой {noun}.</p>
            <div className="mt-3 flex flex-wrap gap-2">
              <ButtonLink to={`/dokumenty/ii?base=${doc.slug}`} variant="secondary" size="sm">Составить с нейросетью</ButtonLink>
              <Button variant="ghost" size="sm" onClick={() => helper.open(`Подходит ли мне: ${doc.title}?`)}>Спросить помощника</Button>
            </div>
          </section>

          {related.length > 0 && (
            <section className="mt-9" aria-labelledby="related-h">
              <h2 id="related-h" className="text-[22px] leading-tight">Ещё в разделе «{doc.category_name}»</h2>
              <ul className="mt-3 flex flex-col gap-2">{related.map((item) => <DocRow key={item.slug} doc={item} />)}</ul>
            </section>
          )}
        </div>
        <aside className="hidden lg:sticky lg:top-[88px] lg:block lg:self-start">{priceBox}</aside>
      </div>

      {/* На телефоне главное действие закреплено под пальцем. */}
      <div className="fixed inset-x-0 bottom-0 z-30 flex items-center gap-3 border-t border-line bg-surface/97 px-4 py-2.5 pb-[calc(10px+env(safe-area-inset-bottom))] backdrop-blur-sm lg:hidden">
        <span className="shrink-0 text-lg font-bold tabular-nums">{rub(doc.price)}</span>
        <ButtonLink to={start} block className="min-w-0 flex-1">{cta}</ButtonLink>
      </div>
    </div>
  );
}
