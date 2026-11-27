import clsx from "clsx";
import { ArrowRight, Menu, WifiOff, X } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { useSession } from "@/lib/session";
import { ThemeMenu } from "@/lib/theme";
import { ButtonLink, Button } from "./ui/Button";
import { Helper } from "./Helper";

const logoSrc = `${import.meta.env.BASE_URL}img/logo-liga.png`;

/* Знак ЛИГИ и название сервиса, как «LIGA Поиск» на соседнем сайте. */
export function Brand({ small }: { small?: boolean }) {  /* шапка и подвал тёмные в обеих темах, знак белый */
  return (
    <Link to="/" aria-label="Лига-Документы, на главную" className="inline-flex min-h-11 items-center gap-2.5 rounded-md text-white">
      <img src={logoSrc} alt="" width={small ? 128 : 154} height={small ? 20 : 24} className={clsx("logo-white w-auto", small ? "h-5" : "h-6 sm:h-7")} />
      <span className={clsx("whitespace-nowrap font-medium text-white/70", small ? "text-[15px]" : "text-[17px] sm:text-lg")}>Документы</span>
    </Link>
  );
}

const NAV = [
  { to: "/dokumenty", label: "Документы", end: true },
  { to: "/dokumenty?cat=packages", label: "Пакеты", end: true },
  { to: "/dokumenty/ii", label: "С нейросетью", end: false },
  { to: "/kalkulyatory", label: "Калькуляторы", end: false },
  { to: "/o-servise", label: "О сервисе", end: true },
];

function useActive() {
  const { pathname, search } = useLocation();
  return (to: string) => {
    if (to.includes("?")) return pathname + search === to;
    if (to === "/dokumenty") return (pathname === "/dokumenty" && !search.includes("cat=packages")) || (/^\/dokumenty\//.test(pathname) && !pathname.startsWith("/dokumenty/ii"));
    return pathname.startsWith(to);
  };
}

/* Шапка: знак слева, разделы по центру, вход и кнопка справа. */
function Header() {
  const { me, ready } = useSession();
  const [open, setOpen] = useState(false);
  const location = useLocation();
  const active = useActive();
  useEffect(() => { setOpen(false); }, [location.pathname, location.search]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  const account = me ? (me.role === "admin" ? { to: "/admin", label: "Панель" } : { to: "/me", label: "Кабинет" }) : { to: "/login", label: "Войти" };
  const onAuth = location.pathname === "/login" || location.pathname === "/register";

  return (
    <header className="bar-dark no-print sticky top-0 z-40">
      <div className="mx-auto grid h-16 w-full max-w-[1200px] grid-cols-[1fr_auto] items-center gap-4 px-4 sm:px-8 xl:grid-cols-[1fr_auto_1fr]">
        <div className="justify-self-start"><Brand /></div>
        <nav aria-label="Основная навигация" className="hidden items-center gap-1 xl:flex">
          {NAV.filter((item) => item.to !== "/o-servise").map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end} aria-current={active(item.to) ? "page" : undefined}
              className={clsx("relative inline-flex min-h-9 items-center rounded-lg px-3 text-[15px] transition-colors", active(item.to) && "bg-white/12",
                active(item.to) ? "text-white" : "text-white/65 hover:text-white")}>
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="flex items-center gap-1.5 justify-self-end sm:gap-2">
          <ThemeMenu />
          {!onAuth && (
            <ButtonLink to={account.to} variant="ghost" size="sm" className={clsx("text-white hover:bg-white/10 max-xl:hidden", !ready && "invisible")}>{account.label}</ButtonLink>
          )}
          <ButtonLink to="/dokumenty" size="sm" className="max-xl:hidden">Составить документ<ArrowRight aria-hidden="true" /></ButtonLink>
          <Button variant="ghost" size="icon" className="text-white hover:bg-white/10 xl:hidden" aria-label={open ? "Закрыть меню" : "Открыть меню"} aria-expanded={open} aria-controls="mobile-nav" onClick={() => setOpen((v) => !v)}>
            {open ? <X aria-hidden="true" /> : <Menu aria-hidden="true" />}
          </Button>
        </div>
      </div>
      {open && (
        <nav id="mobile-nav" aria-label="Мобильная навигация" className="animate-rise border-t border-white/10 bg-[#111113] px-4 pb-4 xl:hidden">
          {NAV.map((item) => (
            <Link key={item.to} to={item.to} aria-current={active(item.to) ? "page" : undefined}
              className={clsx("flex min-h-12 items-center border-b border-white/10 text-base", active(item.to) ? "font-medium text-white" : "text-white/65")}>{item.label}</Link>
          ))}
          {!onAuth && <ButtonLink to={account.to} variant="primary" block className={clsx("mt-4", !ready && "invisible")}>{account.label}</ButtonLink>}
        </nav>
      )}
    </header>
  );
}

/* Подвал на светло-серой плоской панели: знак и описание, две колонки ссылок, строка с правами. */
function Footer() {
  const { meta } = useSession();
  const link = "inline-flex min-h-8 items-center text-white/65 transition-colors hover:text-white";
  return (
    <footer className="foot-dark no-print mt-20">
      <div className="mx-auto grid w-full max-w-[1200px] gap-10 px-4 pt-12 pb-10 sm:px-8 md:grid-cols-[minmax(0,1fr)_auto_auto_auto] md:gap-12 lg:gap-16">
        <div className="max-w-[420px]">
          <Brand small />
          <p className="mt-3 text-sm text-white/65">Составляет договоры, претензии и иски по ответам анкеты: файл Word и памятка со сроками и госпошлиной. Сервис платформы Лига.</p>
        </div>
        <nav aria-label="Сервис" className="flex flex-col text-sm">
          <span className="mb-1.5 text-sm font-medium text-white">Сервис</span>
          <Link to="/dokumenty" className={link}>Каталог</Link>
          <Link to="/dokumenty?cat=packages" className={link}>Пакеты</Link>
          <Link to="/dokumenty/ii" className={link}>С нейросетью</Link>
          <Link to="/kalkulyatory" className={link}>Калькуляторы</Link>
          <Link to="/o-servise" className={link}>О сервисе</Link>
        </nav>
        <nav aria-label="Сервисы платформы" className="flex flex-col text-sm">
          <span className="mb-1.5 text-sm font-medium text-white">Платформа Лига</span>
          {meta?.search_url
            ? <a href={meta.search_url} className={link}>Лига-Поиск</a>
            : <span className="inline-flex min-h-8 items-center text-white/65">Лига-Поиск</span>}
          <span className="max-w-[170px] text-xs leading-snug text-white/45">Подбор юриста. Отдельный сервис платформы.</span>
          {meta?.harness_url
            ? <a href={meta.harness_url} className={link + " mt-2"}>LIGA Harness</a>
            : <span className="mt-2 inline-flex min-h-8 items-center text-white/65">LIGA Harness</span>}
          <span className="max-w-[170px] text-xs leading-snug text-white/45">Программа для работы юриста.</span>
        </nav>
        <nav aria-label="Документы сайта" className="flex flex-col text-sm">
          <span className="mb-1.5 text-sm font-medium text-white">Правила</span>
          <Link to="/dokumenty/oferta" className={link}>Договор-оферта</Link>
          <a href={meta?.privacy_url || "/privacy"} className={link}>Персональные данные</a>
          <Link to="/usloviya" className={link}>Соглашение</Link>
          <Link to="/cookie" className={link}>Cookie</Link>
        </nav>
      </div>
      <div className="border-t border-white/10">
        <p className="mx-auto w-full max-w-[1200px] px-4 py-4 pb-24 text-[13px] text-white/45 sm:px-8 md:pb-4">© {new Date().getFullYear()} Лига-Документы. Сервис готовит проект документа и не даёт юридических консультаций.</p>
      </div>
    </footer>
  );
}

function ConnectionBanner() {
  const [online, setOnline] = useState(navigator.onLine);
  useEffect(() => {
    const sync = () => setOnline(navigator.onLine);
    window.addEventListener("online", sync);
    window.addEventListener("offline", sync);
    return () => { window.removeEventListener("online", sync); window.removeEventListener("offline", sync); };
  }, []);
  if (online) return null;
  return (
    <div role="status" className="no-print flex items-center justify-center gap-2 bg-warn-soft px-4 py-2 text-sm text-ink">
      <WifiOff className="size-4" aria-hidden="true" />Нет подключения к сети. Ответы анкеты сохраняются в этом браузере.
    </div>
  );
}

export function Layout({ children }: { children: ReactNode }) {
  const { pathname } = useLocation();
  const first = useRef(true);
  useEffect(() => {
    window.scrollTo({ top: 0, behavior: "instant" });
    if (first.current) { first.current = false; return; }
    /* Новый экран объявляется экранным диктором: фокус встаёт на заголовок. */
    requestAnimationFrame(() => {
      const heading = document.querySelector<HTMLElement>("#app h1");
      if (heading) { heading.tabIndex = -1; heading.style.outline = "none"; heading.focus({ preventScroll: true }); }
      else document.getElementById("app")?.focus({ preventScroll: true });
    });
  }, [pathname]);
  return (
    <div className="flex min-h-svh flex-col">
      <a href="#app" onClick={(e) => { e.preventDefault(); document.getElementById("app")?.focus(); }}
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-3 focus:z-50 focus:rounded-lg focus:bg-surface focus:px-4 focus:py-2 focus:shadow-float">
        Перейти к содержимому
      </a>
      <ConnectionBanner />
      <Header />
      <main id="app" tabIndex={-1} className="flex-1 outline-none">{children}</main>
      <Footer />
      <Helper />
    </div>
  );
}
