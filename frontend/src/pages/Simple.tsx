import { useEffect } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useHelper } from "@/components/Helper";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Crumbs, LoadError, PageSkeleton } from "@/components/ui/kit";
import { usePage, useTitle } from "@/lib/page";
import type { TextPageData } from "@/lib/types";

export function NotFound() {
  useTitle("Страница не найдена");
  return (
    <div className="mx-auto w-full max-w-[640px] px-4 py-16 sm:px-8 sm:py-24">
      <h1 className="text-[36px] leading-tight">Такой страницы нет</h1>
      <p className="mt-3 text-lg text-muted">Возможно, документ сняли с публикации или в адресе опечатка. Нужный документ найдётся в каталоге.</p>
      <div className="mt-6 flex flex-wrap gap-2">
        <ButtonLink to="/dokumenty">Открыть каталог</ButtonLink>
        <ButtonLink to="/" variant="secondary">На главную</ButtonLink>
      </div>
    </div>
  );
}

/* Правовые тексты собирает сервер из настроек, здесь они только показываются. */
export function TextPage() {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const helper = useHelper();
  const { payload, error, reload } = usePage<TextPageData>(pathname, true);
  useEffect(() => { window.scrollTo({ top: 0, behavior: "instant" }); }, [pathname]);
  if (error) return <LoadError message={error.message} onRetry={reload} />;
  if (!payload) return <PageSkeleton rows={6} />;
  if (payload.status === 404) return <NotFound />;
  const title = payload.title.split(" · ")[0];
  return (
    <div className="mx-auto w-full max-w-[1200px] px-4 pt-6 pb-16 sm:px-8">
      <Crumbs items={[{ label: "Главная", to: "/" }, { label: title }]} />
      <div className="prose-page" dangerouslySetInnerHTML={{ __html: payload.data.html }}
        onClick={(e) => {
          const link = (e.target as HTMLElement).closest("a");
          const href = link?.getAttribute("href");
          if (href?.startsWith("/") && !link?.target) { e.preventDefault(); navigate(href); }
        }} />
      {pathname === "/o-servise" && (
        <div className="mt-8 flex flex-wrap gap-2">
          <ButtonLink to="/dokumenty">Открыть каталог</ButtonLink>
          <Button variant="secondary" onClick={() => helper.open()}>Спросить помощника</Button>
        </div>
      )}
    </div>
  );
}
