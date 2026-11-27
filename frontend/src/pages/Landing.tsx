import { ArrowRight, FileText, Sparkles } from "lucide-react";
import { Link } from "react-router-dom";
import { CATEGORY_ICONS, PackageItem, SearchBox } from "@/components/catalog";
import { useHelper } from "@/components/Helper";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Disclosure, LoadError, PageSkeleton } from "@/components/ui/kit";
import { plural, rub } from "@/lib/format";
import { usePage } from "@/lib/page";
import type { LandingData } from "@/lib/types";

const TASKS = [
  { label: "Продать квартиру", to: "/dokumenty/paket-prodazha-kvartiry" },
  { label: "Сдать жильё", to: "/dokumenty/paket-naym-kvartiry" },
  { label: "Дать деньги в долг", to: "/dokumenty/paket-zaem-nalichnymi" },
  { label: "Вернуть товар", to: "/dokumenty?q=возврат+товара" },
  { label: "Уволиться", to: "/dokumenty/paket-uvolnenie" },
];

const FAQ = [
  { q: "Когда нужно платить?", a: "После заполнения анкеты, когда текст уже собран. Цена указана заранее на странице документа, а перед оплатой можно посмотреть начало готового текста. Оплатить можно картой или через СБП." },
  { q: "Что я получу после оплаты?", a: "Документ в формате Word с вашими данными, который можно распечатать и подписать, и памятку. В памятке написано, что делать по шагам, какие документы собрать, какие действуют сроки, сколько составит госпошлина и куда подавать. Ссылка и чек придут на почту." },
  { q: "Можно ли исправить ответы после оплаты?", a: "Да. Пока документ хранится, можно поправить ответы и скачать его заново без доплаты. Обычный срок хранения 30 дней, затем ответы и текст удаляются автоматически, поэтому файл Word лучше сохранить у себя." },
  { q: "Что происходит с моими данными?", a: "Ответы анкеты нужны только для составления документа. Нейросеть получает текст без ФИО, адресов, телефонов, почты и паспортных данных: их сайт подставляет в готовый документ сам." },
  { q: "Нужно ли регистрироваться?", a: "Для документа по анкете нет: достаточно указать почту. На неё придут ссылка на документ и чек. Кабинет понадобится, чтобы хранить заказы в одном месте, оформить подписку и составлять черновики с нейросетью." },
  { q: "Есть ли подписка?", a: "Да, Лига Плюс: документы и пакеты из каталога без ограничения по числу. Подписка оплачивается на месяц, карта не сохраняется, сама она не продлевается. Цена видна при оплате и в кабинете." },
  { q: "Это заменяет юриста?", a: "Нет. Сервис готовит проект документа и не даёт юридических консультаций. Если дело сложное или сумма большая, покажите документ юристу до подачи." },
];

export function Landing() {
  const { payload, error, reload } = usePage<LandingData>("/");
  const helper = useHelper();
  if (error) return <LoadError message={error.message} onRetry={reload} />;
  if (!payload) return <PageSkeleton />;
  const d = payload.data;
  const STEPS = [
    { title: "Найдите документ или опишите ситуацию", text: "Поиск понимает обычные слова, например «не отдают долг» или «залили соседи». На странице документа написано, когда он нужен, сколько стоит и какие сведения приготовить для анкеты." },
    { title: "Ответьте на вопросы анкеты", text: "Вопросы о сторонах, датах и суммах разбиты на шаги. Ответы сохраняются в этом браузере, поэтому анкету можно закончить позже. На последнем шаге сервис проверит пропуски, даты и суммы и покажет замечания, а исправлять ли их, решаете вы." },
    { title: "Оплатите и скачайте документ", text: `Оплата сразу после анкеты, начало текста можно посмотреть до неё. В файле Word будет полный текст с вашими данными, а в памятке сроки, госпошлина и порядок подачи. Документ хранится ${d.keep_days} ${plural(d.keep_days, "день", "дня", "дней")}, и за это время ответы можно поправить без доплаты.` },
  ];

  return (
    <>
      {/* Первый экран: всё по левому краю, плашка, заголовок, поиск, справа лист документа. */}
      <section aria-labelledby="hero-title" className="border-b border-line">
        <div className="mx-auto grid w-full max-w-[1200px] grid-cols-1 items-center gap-12 px-4 pt-12 pb-16 sm:px-8 sm:pt-20 sm:pb-24 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,0.85fr)]">
          <div className="min-w-0">
            <a href="#packages" className="inline-flex min-h-8 items-center gap-2 rounded-[var(--radius-control)] border border-line-strong bg-surface px-2.5 text-xs transition-colors hover:border-line-hover">
              <b className="font-semibold">Пакеты</b><span aria-hidden="true" className="h-3.5 w-px bg-line-strong" />
              <span className="text-muted">Два документа по одной анкете</span><ArrowRight className="size-3.5 text-muted" aria-hidden="true" />
            </a>
            <h1 id="hero-title" className="mt-6 max-w-[620px] text-[40px] leading-[1.08] font-semibold tracking-[-0.035em] sm:text-[56px]">Договоры, претензии и иски <span className="text-accent">с вашими данными</span></h1>
            <p className="mt-4 max-w-[560px] text-lg leading-relaxed text-muted">Расскажите, что случилось, ответьте на вопросы и получите готовый документ в Word с памяткой: что делать дальше, какие сроки и куда подавать. Цена видна заранее, оплата после заполнения анкеты.</p>
            <div className="mt-8 max-w-[600px]"><SearchBox /></div>
            <div className="mt-4 flex flex-wrap gap-2" aria-label="Частые задачи">
              {TASKS.map((task) => (
                <Link key={task.to} to={task.to} className="inline-flex min-h-9 items-center rounded-full border border-line-strong bg-surface px-3.5 text-sm transition-colors hover:border-line-hover hover:bg-ice pointer-coarse:min-h-11">{task.label}</Link>
              ))}
            </div>
            <dl className="mt-10 grid max-w-[600px] grid-cols-2 gap-x-6 gap-y-5 sm:grid-cols-4">
              {[
                [String(d.docs_count), "документов в каталоге"],
                [String(d.packages_count), plural(d.packages_count, "готовый пакет", "готовых пакета", "готовых пакетов")],
                [rub(d.price_min), "цена от, видна заранее"],
                [String(d.keep_days), `${plural(d.keep_days, "день", "дня", "дней")} хранения и правки`],
              ].map(([value, label]) => (
                <div key={label}>
                  <dd className="font-display text-[28px] leading-none font-semibold tabular-nums sm:text-[32px]">{value}</dd>
                  <dt className="mt-1.5 text-[13px] leading-snug text-muted">{label}</dt>
                </div>
              ))}
            </dl>
          </div>
          <SheetPreview />
        </div>
      </section>

      <section id="packages" aria-labelledby="packages-title" className="mx-auto w-full max-w-[1200px] px-4 pt-16 sm:px-8 sm:pt-24">
        <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-3">
          <div className="max-w-[640px]">
            <h2 id="packages-title" className="text-[28px] leading-tight sm:text-4xl">Пакеты для частых ситуаций</h2>
            <p className="mt-3 text-muted">Для многих ситуаций нужны сразу два документа, например договор и акт. В пакете они заполняются по одной анкете, общие данные вводятся один раз, а оба документа попадают в один файл Word. Это дешевле, чем покупать их по отдельности.</p>
          </div>
          <ButtonLink to="/dokumenty?cat=packages" variant="secondary" size="sm">Все пакеты<ArrowRight aria-hidden="true" /></ButtonLink>
        </div>
        <div className="mt-8 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {d.packages.map((offer) => <PackageItem key={offer.slug} offer={offer} />)}
        </div>
      </section>

      {/* Блок 21st.dev «Split Content Section»: слева заголовок и кнопка, справа шаги. */}
      <section id="how" aria-labelledby="how-title" className="mx-auto grid w-full max-w-[1200px] gap-10 px-4 pt-16 sm:px-8 sm:pt-24 lg:grid-cols-2 lg:gap-16">
        <div className="lg:sticky lg:top-28 lg:self-start">
          <h2 id="how-title" className="text-[28px] leading-tight sm:text-4xl">Как получить документ</h2>
          <p className="mt-3 max-w-[420px] text-muted">Для документа по анкете регистрация не нужна, ссылка на файл и чек придут на почту.</p>
          <div className="mt-6 flex flex-wrap gap-2">
            <ButtonLink to="/dokumenty">Открыть каталог</ButtonLink>
            <ButtonLink to="/o-servise" variant="ghost">Подробнее о сервисе</ButtonLink>
          </div>
        </div>
        <ol className="flex flex-col gap-3">
          {STEPS.map((step, i) => (
            <li key={step.title} className="flex gap-4 rounded-[var(--radius-panel)] border border-line bg-surface p-5 sm:gap-5">
              <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-ink text-sm font-semibold text-page tabular-nums" aria-hidden="true">{i + 1}</span>
              <div>
                <h3 className="text-[17px] leading-snug font-semibold tracking-tight">{step.title}</h3>
                <p className="mt-1.5 text-[15px] text-muted">{step.text}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section id="catalog" aria-labelledby="catalog-title" className="mx-auto w-full max-w-[1200px] px-4 pt-16 sm:px-8 sm:pt-24">
        <h2 id="catalog-title" className="text-[28px] leading-tight sm:text-4xl">Разделы каталога</h2>
        <ul className="mt-8 grid gap-x-8 sm:grid-cols-2 lg:grid-cols-3">
          {d.categories.map((category) => {
            const Icon = CATEGORY_ICONS[category.id] ?? CATEGORY_ICONS[""];
            return (
              <li key={category.id}>
                <Link to={`/dokumenty?cat=${category.id}`} className="group flex min-h-13 items-center gap-3 border-b border-line py-2.5">
                  <span className="flex size-8 shrink-0 items-center justify-center rounded-md bg-ice transition-colors group-hover:bg-accent group-hover:text-on-accent">
                    <Icon className="size-4" aria-hidden="true" />
                  </span>
                  <span className="min-w-0 flex-1 font-medium">{category.name}</span>
                  <span className="text-sm text-muted tabular-nums">{category.count}</span>
                </Link>
              </li>
            );
          })}
        </ul>
      </section>

      {/* Блок 21st.dev «FAQ 3»: шапка по центру, узкий список, открыт один ответ. */}
      <section aria-labelledby="faq-title" className="mx-auto w-full max-w-[1200px] px-4 pt-16 sm:px-8 sm:pt-24">
        <div className="mx-auto max-w-[760px] text-center">
          <h2 id="faq-title" className="text-[28px] leading-tight sm:text-4xl">Частые вопросы</h2>
          <p className="mx-auto mt-3 max-w-[520px] text-muted">Об оплате, правке ответов и о том, что происходит с вашими данными.</p>
        </div>
        <div className="mx-auto mt-10 max-w-[760px] border-t border-line">
          {FAQ.map((item) => <Disclosure key={item.q} name="faq" title={item.q}><p>{item.a}</p></Disclosure>)}
        </div>
      </section>

      {/* Блок 21st.dev «Call to Action»: светлая плашка, заголовок и кнопки по центру. */}
      <section aria-labelledby="cta-title" className="mx-auto w-full max-w-[1200px] px-4 pt-16 sm:px-8 sm:pt-24">
        <div className="rounded-[var(--radius-panel)] bg-[#111113] px-5 py-12 text-center text-white ring-1 ring-white/10 sm:py-20">
          <h2 id="cta-title" className="text-[28px] leading-tight sm:text-4xl">Не нашли свою ситуацию?</h2>
          <p className="mx-auto mt-3 max-w-[520px] text-white/65">Помощник подберёт документ из каталога, а нейросеть составит черновик по описанию.</p>
          <div className="mt-7 flex flex-col justify-center gap-2 sm:flex-row">
            <Button onClick={() => helper.open()}><Sparkles aria-hidden="true" />Спросить помощника</Button>
            <ButtonLink to="/dokumenty/ii" variant="ghost" className="border-white/25 text-white hover:bg-white/10">Составить с нейросетью</ButtonLink>
          </div>
        </div>
      </section>
    </>
  );
}

/* Лист документа на первом экране: пример того, как ответы анкеты встают в текст. Не настоящий заказ. */
function SheetPreview() {
  const field = "rounded-sm bg-ice-strong px-1 text-ink";
  return (
    <div aria-hidden="true" className="relative mx-auto hidden w-full max-w-[440px] lg:block">
      <div className="paper relative rounded-[var(--radius-panel)] border border-line-strong px-8 py-7 text-[13px] leading-[1.55] ">
        <p className="d-r">Генеральному директору<br />ООО <span className={field}>«Название магазина»</span></p>
        <p className="d-r d-gap">от <span className={field}>Фамилия И. О.</span></p>
        <p className="d-c d-gap font-bold">ПРЕТЕНЗИЯ<br />о возврате денежных средств</p>
        <p className="d-j d-gap"><span className={field}>12 октября 2026 г.</span> мной приобретён товар стоимостью <span className={field}>24 990 ₽</span>. В течение семи дней после получения я отказываюсь от товара, что допускается статьёй 26.1 Закона «О защите прав потребителей».</p>
        <p className="d-j">Прошу вернуть уплаченную сумму в течение десяти дней.</p>
        <div className="mt-5 flex items-center gap-2 border-t border-dashed border-line-strong pt-3 font-sans text-xs text-muted">
          <FileText className="size-3.5" />Пример: поля подставляются из анкеты
        </div>
      </div>
    </div>
  );
}
