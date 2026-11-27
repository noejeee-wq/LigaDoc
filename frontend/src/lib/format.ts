const NBSP = " ";

export const rub = (value: number) => String(value).replace(/\B(?=(\d{3})+(?!\d))/g, NBSP) + NBSP + "₽";

export function plural(n: number, one: string, few: string, many: string) {
  const m10 = n % 10;
  const m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return one;
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
  return many;
}

export const countDocs = (n: number) => `${n}${NBSP}${plural(n, "документ", "документа", "документов")}`;

export const dateTime = (ts: number) =>
  new Date(ts * 1000).toLocaleString("ru-RU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

export const dateOnly = (ts: number) => new Date(ts * 1000).toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" });

/* Сумма принимается в любом виде, в поле показывается с пробелами между тысячами. */
export function formatMoney(raw: string) {
  const clean = raw.replace(/[\s ₽]/g, "").replace(",", ".");
  if (!/^\d+(\.\d{0,2})?$/.test(clean)) return raw;
  const [whole, cents] = clean.split(".");
  const grouped = whole.replace(/^0+(?=\d)/, "").replace(/\B(?=(\d{3})+(?!\d))/g, NBSP);
  return cents ? `${grouped},${cents}` : grouped;
}

/* Короткие слова держатся со следующим, тире с предыдущим. */
const SHORT = /(^|[\s («])(а|в|во|и|к|ко|о|об|с|со|у|на|не|ни|но|по|за|из|от|до|для|без|при|про|над|под|что|как|или|это|№) +/gi;
export const typographer = (text: string) => text.replace(SHORT, `$1$2${NBSP}`).replace(SHORT, `$1$2${NBSP}`).replace(/ +—/g, `${NBSP}—`);

/* Безопасно читает и пишет в память браузера: в приватном режиме она может быть недоступна. */
export const store = {
  get(key: string) {
    try { return localStorage.getItem("metida." + key); } catch { return null; }
  },
  set(key: string, value: string | null) {
    try {
      if (value === null || value === "") localStorage.removeItem("metida." + key);
      else localStorage.setItem("metida." + key, value);
    } catch { /* без памяти браузера всё работает, просто не сохраняется */ }
  },
};
