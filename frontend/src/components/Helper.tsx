import clsx from "clsx";
import { Clock, MessageCirclePlus, Send, Sparkles, Trash2, X } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "@/lib/api";
import { rub, store } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { HelperDoc, HelperMessage } from "@/lib/types";
import { Button } from "./ui/Button";

const KEY = "metida:helper";
const HINTS = ["Хочу продать квартиру", "Сдать жильё", "Когда нужно платить?", "Как скачать документ?"];
const WELCOME = "Опишите своими словами, что случилось. Подскажу, какой документ из каталога нужен и в каком порядке его подавать.";

type LocalChat = { id: string; title: string; ts: number; messages: HelperMessage[] };
type ChatRow = { id: string; title: string; updated_at: number };
type Chat = { id: string | null; messages: HelperMessage[] };

const load = (): LocalChat[] => { try { return JSON.parse(store.get(KEY) || "[]") as LocalChat[]; } catch { return []; } };
const save = (list: LocalChat[]) => store.set(KEY, JSON.stringify(list.slice(0, 20)));

type Control = { open: (question?: string) => void };
const Context = createContext<Control>({ open: () => {} });
export const useHelper = () => useContext(Context);

const Pending = createContext<{ state: { open: boolean; question: string | null }; set: (open: boolean, question?: string | null) => void } | null>(null);

export function HelperProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<{ open: boolean; question: string | null }>({ open: false, question: null });
  const set = useCallback((open: boolean, question: string | null = null) => setState({ open, question }), []);
  const control = useMemo<Control>(() => ({ open: (question) => set(true, question ?? null) }), [set]);
  const pending = useMemo(() => ({ state, set }), [state, set]);
  return <Context.Provider value={control}><Pending.Provider value={pending}>{children}</Pending.Provider></Context.Provider>;
}

function DocLink({ doc, onOpen }: { doc: HelperDoc; onOpen: () => void }) {
  return (
    <Link to={doc.url} onClick={onOpen} className="flex flex-col gap-0.5 rounded-[var(--radius-control)] border border-line bg-surface p-3 no-underline transition-colors hover:border-brand/50 hover:bg-page">
      <b className="text-sm font-semibold text-ink">{doc.title}</b>
      {doc.summary && <span className="text-sm text-muted line-clamp-2">{doc.summary}</span>}
      <span className="mt-1 text-sm font-semibold text-brand-deep">{doc.price ? `${rub(doc.price)}, открыть анкету` : "Открыть анкету"}</span>
    </Link>
  );
}

function Bubble({ message, previous, onOpen }: { message: HelperMessage; previous?: string; onOpen: () => void }) {
  const paragraphs = message.text.split(/\n+/);
  if (message.role === "user") {
    return <div className="ml-auto max-w-[88%] rounded-2xl rounded-br-md bg-brand px-3.5 py-2.5 text-sm text-on-brand">{paragraphs.map((p, i) => <p key={i}>{p}</p>)}</div>;
  }
  return (
    <div className="flex max-w-[94%] flex-col gap-2">
      <div className="flex flex-col gap-1.5 rounded-2xl rounded-bl-md bg-ice px-3.5 py-2.5 text-sm text-muted">{paragraphs.map((p, i) => <p key={i}>{p}</p>)}</div>
      {message.documents?.map((doc) => <DocLink key={doc.url} doc={doc} onOpen={onOpen} />)}
      {message.custom && (
        <DocLink onOpen={onOpen} doc={{ title: "Составить с нейросетью", summary: "Готового документа нет. Нейросеть подготовит черновик по описанию.", url: `/dokumenty/ii?d=${encodeURIComponent((previous || "").slice(0, 1500))}` }} />
      )}
    </div>
  );
}

export function Helper() {
  const pending = useContext(Pending);
  const { me } = useSession();
  const [chat, setChat] = useState<Chat>({ id: null, messages: [] });
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [history, setHistory] = useState<ChatRow[] | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const launcher = useRef<HTMLButtonElement>(null);
  const open = pending?.state.open ?? false;
  const signedIn = !!me;

  const close = useCallback(() => { pending?.set(false); launcher.current?.focus(); }, [pending]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, close]);

  useEffect(() => { if (open) input.current?.focus({ preventScroll: true }); }, [open]);
  useEffect(() => {
    const el = list.current;
    if (!el) return;
    /* Длинный ответ читается с начала: документы под ним видны при прокрутке. */
    const last = chat.messages[chat.messages.length - 1];
    const bubble = el.lastElementChild as HTMLElement | null;
    el.scrollTop = !busy && last?.role === "assistant" && bubble ? bubble.offsetTop - 12 : el.scrollHeight;
  }, [chat, busy, open]);

  const ask = useCallback(async (raw: string) => {
    const value = raw.trim();
    if (value.length < 3) { input.current?.focus(); return; }
    setBusy(true);
    setShowHistory(false);
    setText("");
    let current: Chat = { id: chat.id ?? (signedIn ? null : "l" + Date.now().toString(36)), messages: [...chat.messages, { role: "user", text: value }] };
    setChat(current);
    try {
      const recent = current.messages.slice(0, -1).slice(-10).map((m) => ({ role: m.role, text: m.text }));
      const r = await api<{ reply: string; documents?: HelperDoc[]; custom?: boolean; chat_id?: string }>("helper/ask", { message: value, chat_id: signedIn ? current.id : null, history: recent });
      current = { id: signedIn && r.chat_id ? r.chat_id : current.id, messages: [...current.messages, { role: "assistant", text: r.reply, documents: r.documents ?? [], custom: !!r.custom }] };
    } catch (error) {
      current = { ...current, messages: [...current.messages, { role: "assistant", text: error instanceof ApiError ? error.message : "Не получилось ответить. Попробуйте ещё раз." }] };
    }
    setChat(current);
    setBusy(false);
    if (!signedIn && current.id) {
      save([{ id: current.id, title: current.messages[0].text.slice(0, 70), ts: Date.now(), messages: current.messages }, ...load().filter((c) => c.id !== current.id)]);
    }
    input.current?.focus({ preventScroll: true });
  }, [chat, signedIn]);

  const question = pending?.state.question;
  const clearQuestion = pending?.set;
  useEffect(() => {
    if (open && question && !busy) { clearQuestion?.(true, null); void ask(question); }
  }, [open, question, busy, ask, clearQuestion]);

  const toggleHistory = async () => {
    const next = !showHistory;
    setShowHistory(next);
    if (!next) return;
    setHistory(null);
    if (signedIn) {
      try { setHistory((await api<{ chats: ChatRow[] }>("helper/chats")).chats); } catch { setHistory([]); }
    } else setHistory(load().map((c) => ({ id: c.id, title: c.title, updated_at: Math.round(c.ts / 1000) })));
  };

  const openChat = async (id: string) => {
    if (signedIn) {
      try {
        const r = await api<{ id: string; messages: HelperMessage[] }>("helper/chats/" + id);
        setChat({ id: r.id, messages: r.messages });
      } catch { return; }
    } else {
      const found = load().find((c) => c.id === id);
      if (!found) return;
      setChat({ id: found.id, messages: found.messages });
    }
    setShowHistory(false);
  };

  const removeChat = async (id: string) => {
    if (signedIn) { try { await api(`helper/chats/${id}/delete`, {}); } catch { return; } }
    else save(load().filter((c) => c.id !== id));
    if (chat.id === id) setChat({ id: null, messages: [] });
    setHistory((rows) => rows?.filter((r) => r.id !== id) ?? null);
  };

  const hide = () => pending?.set(false);

  return (
    <div className="no-print">
      {open && (
        <section role="dialog" aria-label="Помощник по подбору документа"
          className="animate-rise fixed inset-x-3 bottom-[calc(76px+env(safe-area-inset-bottom))] z-40 flex h-[min(560px,calc(100dvh-104px))] origin-bottom-right flex-col overflow-hidden rounded-[var(--radius-panel)] border border-line bg-surface shadow-float helper-panel sm:inset-x-auto sm:right-6 sm:w-[390px]">
          <header className="flex items-center gap-1 border-b border-line py-2 pr-2 pl-4">
            <div className="min-w-0 flex-1">
              <b className="block text-sm font-bold">Помощник</b>
              <span className="block text-sm text-muted">Подбор документа и ответы о сервисе</span>
            </div>
            <Button variant="ghost" size="icon" aria-label="История диалогов" aria-expanded={showHistory} onClick={() => void toggleHistory()}><Clock aria-hidden="true" /></Button>
            <Button variant="ghost" size="icon" aria-label="Новый диалог" onClick={() => { setChat({ id: null, messages: [] }); setShowHistory(false); input.current?.focus(); }}><MessageCirclePlus aria-hidden="true" /></Button>
            <Button variant="ghost" size="icon" aria-label="Закрыть помощника" onClick={close}><X aria-hidden="true" /></Button>
          </header>

          {showHistory ? (
            <div className="flex-1 overflow-y-auto overscroll-contain p-2">
              {history === null && <p className="p-3 text-sm text-muted">Загружаем диалоги…</p>}
              {history?.length === 0 && <p className="p-3 text-sm text-muted">Здесь появятся ваши диалоги.{signedIn ? "" : " После входа они сохраняются на сайте."}</p>}
              {history?.map((row) => (
                <div key={row.id} className="flex items-center gap-1">
                  <button type="button" onClick={() => void openChat(row.id)} className="min-w-0 flex-1 rounded-lg px-3 py-2 text-left transition-colors hover:bg-ice">
                    <b className="block truncate text-sm font-semibold">{row.title}</b>
                    <span className="text-sm text-muted">{new Date(row.updated_at * 1000).toLocaleDateString("ru-RU")}</span>
                  </button>
                  <Button variant="ghost" size="icon" aria-label={`Удалить диалог «${row.title}»`} onClick={() => void removeChat(row.id)}><Trash2 aria-hidden="true" /></Button>
                </div>
              ))}
            </div>
          ) : (
            <div ref={list} role="log" aria-live="polite" className="relative flex flex-1 flex-col gap-3 overflow-y-auto overscroll-contain p-4">
              {chat.messages.length === 0 ? (
                <>
                  <Bubble message={{ role: "assistant", text: WELCOME }} onOpen={hide} />
                  <div className="flex flex-wrap gap-1.5">
                    {HINTS.map((hint) => (
                      <button key={hint} type="button" onClick={() => void ask(hint)} className="min-h-9 rounded-lg border border-line-strong bg-surface px-3 text-sm font-medium transition-colors hover:bg-ice pointer-coarse:min-h-11">{hint}</button>
                    ))}
                  </div>
                </>
              ) : chat.messages.map((message, i) => (
                <Bubble key={i} message={message} previous={chat.messages[i - 1]?.text} onOpen={hide} />
              ))}
              {busy && (
                <div className="flex w-fit items-center gap-1 rounded-2xl rounded-bl-md bg-ice px-3.5 py-3" role="status" aria-label="Помощник отвечает">
                  {[0, 1, 2].map((i) => <i key={i} className="size-1.5 rounded-full bg-muted" style={{ animation: `typing 1.2s ${i * 0.15}s infinite` }} />)}
                </div>
              )}
            </div>
          )}

          <form className="flex items-end gap-2 border-t border-line p-3" onSubmit={(e) => { e.preventDefault(); if (!busy) void ask(text); }}>
            <textarea ref={input} rows={1} maxLength={1500} value={text} aria-label="Сообщение помощнику" placeholder="Напишите сообщение"
              onChange={(e) => { setText(e.target.value); e.target.style.height = "44px"; e.target.style.height = Math.min(120, e.target.scrollHeight) + "px"; }}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (!busy) void ask(text); } }}
              className="h-11 max-h-[120px] min-h-11 flex-1 resize-none rounded-[var(--radius-control)] border border-line-strong bg-page px-3 py-2.5 text-base leading-snug focus:border-brand focus:outline-none focus:ring-3 focus:ring-brand/15 sm:text-sm" />
            <Button type="submit" size="icon" className="!size-11" aria-label="Отправить сообщение" loading={busy}><Send aria-hidden="true" /></Button>
          </form>
          <p className="px-4 pb-3 text-sm leading-snug text-muted">Подсказка, а не юридическая консультация. Паспорт, телефон и почту сюда не вводите.</p>
        </section>
      )}
      <button ref={launcher} type="button" aria-haspopup="dialog" aria-expanded={open} onClick={() => (open ? close() : pending?.set(true))}
        className={clsx("helper-launch fixed right-4 bottom-[calc(14px+env(safe-area-inset-bottom))] z-30 min-h-11 inline-flex items-center gap-2 rounded-full border border-accent bg-accent px-4 text-[15px] font-medium sm:min-h-12 sm:px-5 text-on-accent shadow-float transition-[opacity,transform] duration-150 hover:opacity-90 active:translate-y-px sm:right-6 sm:bottom-5")}>
        {open ? <X className="size-4" aria-hidden="true" /> : <Sparkles className="size-4" aria-hidden="true" />}{open ? "Свернуть" : <><span className="sm:hidden">Помощь</span><span className="max-sm:hidden">Подобрать документ</span></>}
      </button>
    </div>
  );
}
