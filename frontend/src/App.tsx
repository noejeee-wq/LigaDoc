import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { PageSkeleton } from "./components/ui/kit";
import { Catalog } from "./pages/Catalog";
import { DocPage } from "./pages/DocPage";
import { Landing } from "./pages/Landing";
import { NotFound, TextPage } from "./pages/Simple";

/* Главная, каталог и страница документа идут в основном файле: с них приходят люди и поисковики.
   Остальное загружается при переходе, чтобы первый экран открывался быстрее. */
const Questionnaire = lazy(() => import("./pages/Questionnaire").then((m) => ({ default: m.Questionnaire })));
const Order = lazy(() => import("./pages/Order").then((m) => ({ default: m.Order })));
const AiForm = lazy(() => import("./pages/Ai").then((m) => ({ default: m.AiForm })));
const AiResult = lazy(() => import("./pages/Ai").then((m) => ({ default: m.AiResult })));
const Calc = lazy(() => import("./pages/Calc").then((m) => ({ default: m.Calc })));
const Login = lazy(() => import("./pages/Auth").then((m) => ({ default: m.Login })));
const Register = lazy(() => import("./pages/Auth").then((m) => ({ default: m.Register })));
const Forgot = lazy(() => import("./pages/Auth").then((m) => ({ default: m.Forgot })));
const Reset = lazy(() => import("./pages/Auth").then((m) => ({ default: m.Reset })));
const Me = lazy(() => import("./pages/Cabinet").then((m) => ({ default: m.Me })));
const Security = lazy(() => import("./pages/Cabinet").then((m) => ({ default: m.Security })));
const Admin = lazy(() => import("./pages/Admin"));

const later = (page: ReactNode) => <Suspense fallback={<PageSkeleton rows={4} />}>{page}</Suspense>;

export function App() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/dokumenty" element={<Catalog />} />
        <Route path="/dokumenty/ii" element={later(<AiForm />)} />
        <Route path="/dokumenty/ii/:id" element={later(<AiResult />)} />
        <Route path="/dokumenty/oferta" element={<TextPage />} />
        <Route path="/dokumenty/moi" element={<Navigate to="/me" replace />} />
        <Route path="/dokumenty/zakaz/:id" element={later(<Order />)} />
        <Route path="/dokumenty/:slug" element={<DocPage />} />
        <Route path="/dokumenty/:slug/anketa" element={later(<Questionnaire />)} />
        <Route path="/kalkulyatory" element={later(<Calc />)} />
        <Route path="/kalkulyatory/:slug" element={later(<Calc />)} />
        <Route path="/o-servise" element={<TextPage />} />
        <Route path="/privacy" element={<TextPage />} />
        <Route path="/soglasie" element={<TextPage />} />
        <Route path="/cookie" element={<TextPage />} />
        <Route path="/usloviya" element={<TextPage />} />
        <Route path="/login" element={later(<Login />)} />
        <Route path="/register" element={later(<Register />)} />
        <Route path="/forgot" element={later(<Forgot />)} />
        <Route path="/reset" element={later(<Reset />)} />
        <Route path="/me" element={later(<Me />)} />
        <Route path="/security" element={later(<Security />)} />
        <Route path="/admin" element={later(<Admin />)} />
        <Route path="/admin/doc/:slug" element={later(<Admin />)} />
        <Route path="/admin/:tab" element={later(<Admin />)} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Layout>
  );
}