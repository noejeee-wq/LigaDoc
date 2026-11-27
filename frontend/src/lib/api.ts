/* Запросы к Python-серверу. Ошибка всегда приходит в одном виде: текст и, если есть, поля формы. */
export class ApiError extends Error {
  status: number;
  fields: Record<string, string>;
  need?: string;
  offline: boolean;

  constructor(message: string, status = 0, fields: Record<string, string> = {}, need?: string, offline = false) {
    super(message);
    this.status = status;
    this.fields = fields;
    this.need = need;
    this.offline = offline;
  }
}

export const NETWORK_ERROR = "Нет связи с сервером. Проверьте интернет и попробуйте ещё раз.";
const SERVER_ERROR = "Сервер не ответил. Попробуйте ещё раз через минуту.";

type Payload = { error?: unknown; fields?: Record<string, string>; need?: string };

async function failure(res: Response): Promise<ApiError> {
  const data: Payload = await res.json().catch(() => ({}));
  const message = typeof data.error === "string" ? data.error
    : data.error && typeof data.error === "object" && "message" in data.error ? String(data.error.message)
    : SERVER_ERROR;
  return new ApiError(message, res.status, data.fields ?? {}, data.need);
}

export async function api<T = unknown>(path: string, body?: unknown): Promise<T> {
  const post = body !== undefined;
  let res: Response;
  try {
    res = await fetch("/api/" + path, {
      method: post ? "POST" : "GET",
      credentials: "same-origin",
      headers: post ? { "Content-Type": "application/json" } : {},
      body: post ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(NETWORK_ERROR, 0, {}, undefined, true);
  }
  if (!res.ok) throw await failure(res);
  return res.json() as Promise<T>;
}

export type PagePayload<T = unknown> = {
  title: string;
  page: string;
  data: T;
  status?: number;
  redirected?: string;
};

/* Данные страницы: тот же адрес и обработчик, что у серверной версии, но в JSON. */
export async function fetchPage<T>(url: string, signal?: AbortSignal): Promise<PagePayload<T>> {
  let res: Response;
  try {
    res = await fetch(url, { headers: { "X-Liga-Page": "1", Accept: "application/json" }, credentials: "same-origin", signal });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(NETWORK_ERROR, 0, {}, undefined, true);
  }
  const payload = (await res.json().catch(() => null)) as PagePayload<T> | null;
  if (!payload) throw new ApiError(SERVER_ERROR, res.status);
  const target = new URL(res.url);
  const requested = new URL(url, location.href);
  return { ...payload, status: res.status, redirected: target.pathname !== requested.pathname ? target.pathname + target.search : undefined };
}
