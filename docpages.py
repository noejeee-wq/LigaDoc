"""Страницы документов с обычными адресами (их видят поисковики): /dokumenty, /dokumenty/<адрес>,
а также sitemap.xml и robots.txt.

Интерфейс сайта — приложение на React (frontend/, сборка в static/app). Каждая страница отдаётся двумя способами:
- обычный запрос получает HTML: разметка для поисковиков и браузеров без JavaScript и данные страницы рядом, чтобы приложению не нужен был второй запрос;
- запрос с заголовком X-Liga-Page получает те же данные в JSON: так приложение переходит между страницами без перезагрузки."""
import html
import json
import re
from urllib.parse import urlencode

from aiohttp import web

import db
import docgen
import documents
import legal_docs
from auth import user
from config import config

e = lambda v: html.escape(str(v if v is not None else ""), quote=True)  # noqa: E731
DEFAULT_TITLE = "<title>Лига-Документы — договоры, претензии и иски по анкете</title>"

# Значки разделов: простые контуры 24×24
ICONS = {
    "pretenzii": '<path d="M5 4h10l4 4v12H5z"/><path d="M15 4v4h4"/><path d="M12 10v4M12 16.5v.5"/>',
    "v-sud": '<path d="M12 3v18M5 21h14M6 7h12"/><path d="M6 7l-3 6a3 3 0 0 0 6 0zM18 7l-3 6a3 3 0 0 0 6 0z"/>',
    "zhaloby": '<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16v.5"/>',
    "zayavleniya": '<path d="M6 3h9l3 3v15H6z"/><path d="M9 10h6M9 14h6M9 18h3"/>',
    "rabota": '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M9 7V5h6v2M3 13h18"/>',
    "dogovory": '<path d="M7 3h7l4 4v14H7z"/><path d="M10 13l2 2 4-4"/>',
    "raspiski": '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2z"/><path d="M9 8h6M9 12h6"/>',
    "doverennosti": '<path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/><path d="M9 12l2 2 4-4"/>',
    "soglasheniya": '<path d="M3 12l4-4 4 3 3-3 7 6"/><path d="M7 15l3 3M11 14l3 3"/>',
    "semya": '<circle cx="8" cy="8" r="3"/><circle cx="17" cy="10" r="2.2"/><path d="M3 20c0-3.5 2.5-6 5-6s5 2.5 5 6M14 20c0-2.5 1.5-4.5 3.5-4.5S21 17.5 21 20"/>',
    "nasledstvo": '<path d="M4 20V10l8-6 8 6v10z"/><path d="M9 20v-6h6v6"/>',
    "nedvizhimost": '<path d="M3 21h18M5 21V8l7-4 7 4v13"/><path d="M9 12h2M13 12h2M9 16h2M13 16h2"/>',
    "avto": '<path d="M4 15l1.5-5A2 2 0 0 1 7.4 8.5h9.2a2 2 0 0 1 1.9 1.5L20 15v3H4z"/><circle cx="8" cy="18" r="1.6"/><circle cx="16" cy="18" r="1.6"/>',
    "gosorgany": '<path d="M3 9l9-5 9 5M5 9v9M9.5 9v9M14.5 9v9M19 9v9M3 20h18"/>',
    "biznes": '<path d="M4 20V9h6v11M10 20V4h10v16M7 13h0M14 8h2M14 12h2M14 16h2"/>',
    "template": '<path d="M6 3h9l3 3v15H6z"/><path d="M9 9h6M9 13h6M9 17h4"/>',
}


def icon(name: str, size: int = 22) -> str:
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONS.get(name, ICONS["template"])}</svg>')


def rub(v: int) -> str:
    return f"{v:,}".replace(",", " ") + " ₽"


STATIC = __import__("pathlib").Path(__file__).parent / "static"
CUR = ' aria-current="page"'


PAGE_HEADER = "X-Liga-Page"
_page_html: tuple[float, str] | None = None


def page_html() -> str:
    """Оболочка из сборки React. Перечитывается, когда файл изменился: после новой сборки не нужен перезапуск."""
    global _page_html
    source = STATIC / "app" / "index.html"
    try:
        stamp = source.stat().st_mtime
    except OSError:
        raise RuntimeError("Нет сборки интерфейса static/app/index.html. Выполните: cd frontend && npm install && npm run build")
    if not _page_html or _page_html[0] != stamp:
        text = source.read_text(encoding="utf-8")
        _page_html = (stamp, text.replace('content="/static/assets/docpravo-symbol.png"', f'content="{config.site_url}/static/assets/docpravo-symbol.png"'))
    return _page_html[1]


def shell(request: web.Request, title: str, description: str, path: str, content: str, data: dict | None = None, page: str = "docs",
          noindex: bool = False, status: int = 200, boot_path: str | None = None) -> web.Response:
    """Страница сайта: HTML в оболочке приложения или, по заголовку X-Liga-Page, её данные в JSON."""
    if page == "legal":
        data = {"html": content}
    payload = {"title": title, "page": page, "data": data}
    headers = {"Cache-Control": "no-cache", "Vary": PAGE_HEADER}
    if request.headers.get(PAGE_HEADER):
        return web.json_response(payload, status=status, headers=headers)
    text = page_html()
    url = config.site_url + path
    head = (f'<link rel="canonical" href="{e(url)}">\n<meta property="og:url" content="{e(url)}">'
            + ('\n<meta name="robots" content="noindex">' if noindex else ""))
    text = text.replace(DEFAULT_TITLE, f"<title>{e(title)}</title>\n{head}")
    text = text.replace('<meta property="og:title" content="Лига-Документы — договоры, претензии и иски по анкете">',
                        f'<meta property="og:title" content="{e(title)}">')
    text = re.sub(r'<meta (name="description"|property="og:description") content="[^"]*">',
                  lambda m: f'<meta {m.group(1)} content="{e(description)}">', text)
    boot = dict(payload, path=boot_path or request.path_qs, status=status)
    script = ('<script type="application/json" id="boot-data">'
              + json.dumps(boot, ensure_ascii=False).replace("<", "\\u003c") + "</script>")
    # Ищем main по id, а не по точной строке: в 0.14.2 у него появился tabindex, и замена молча
    # перестала срабатывать — серверные страницы документов открывались пустыми.
    text, found = re.subn(r'<main id="app"[^>]*></main>',
                          lambda m: f'<main id="app" tabindex="-1" class="dc-main" data-server="{page}">{content}</main>',
                          text, count=1)
    if not found:
        raise RuntimeError("В static/app/index.html нет <main id=\"app\">")
    text = text.replace("</body>", script + "\n</body>", 1)
    return web.Response(text=text, content_type="text/html", status=status, headers=headers)


def public_card(d: dict) -> dict:
    """Строка каталога для приложения: только то, что показывается."""
    return {"slug": d["slug"], "title": d["title"], "summary": d["summary"], "category": d["category"],
            "category_name": d["category_name"], "price": d["price"], "popular": bool(d["popular"])}


def offer_data(d: dict, catalog: dict) -> dict:
    """Пакет для приложения: ситуация, состав и экономия по текущим ценам документов."""
    slug = d["slug"]
    parts, separate, saving = documents.package_offer(slug, catalog)
    return {"slug": slug, "label": documents.PACKAGE_LABELS[slug][0], "summary": d["summary"].split(". ", 1)[0].rstrip(".") + ".",
            "price": d["price"], "separate": separate, "saving": saving, "question": documents.package_question(slug),
            "parts": [{"slug": p["slug"], "title": p["title"], "price": p["price"]} for p in parts]}


def category_list(docs: list[dict]) -> list[dict]:
    return [{"id": k, "name": v, "count": sum(1 for d in docs if d["category"] == k and d["slug"] not in documents.PACKAGE_CONTENTS)}
            for k, v in documents.CATEGORIES]


def crumbs(items: list[tuple[str, str]]) -> str:
    parts = [f'<a href="{e(h)}">{e(t)}</a>' if h else f'<span aria-current="page">{e(t)}</span>' for t, h in items]
    sep = ' <span aria-hidden="true">›</span> '
    return f'<nav class="dc-crumbs" aria-label="Навигация">{sep.join(parts)}</nav>'


def doc_row(d: dict) -> str:
    """Строка справочника (0.18.0): название, одна строка пояснения, цена; нажимается вся строка."""
    return (f'<li><a class="dc-row" href="/dokumenty/{e(d["slug"])}"><span class="dc-row-t"><b>{e(d["title"])}</b>'
            f'<small>{e(d["summary"])}</small></span><span class="dc-row-p">{rub(d["price"])}</span>'
            f'<svg class="dc-row-go" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg></a></li>')


CATALOG_ICONS = {
    "": "layout-grid", "popular": "star", "pretenzii": "file-warning", "v-sud": "scale",
    "zhaloby": "message-square-warning", "zayavleniya": "clipboard-pen-line",
    "rabota": "briefcase-business", "dogovory": "file-pen-line", "raspiski": "receipt-text",
    "doverennosti": "shield-check", "soglasheniya": "handshake", "semya": "users-round",
    "nasledstvo": "scroll-text", "nedvizhimost": "building-2", "avto": "car-front",
    "gosorgany": "landmark", "biznes": "store",
}


def catalog_icon(category: str) -> str:
    name = CATALOG_ICONS.get(category, "layout-grid")
    return (f'<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            f'<use href="/static/assets/catalog-icons.svg#{name}"></use></svg>')


def doc_rows(docs: list[dict]) -> str:
    return f'<ul class="dc-rows">{"".join(doc_row(documents.card(d)) for d in docs)}</ul>'


def package_panel(d: dict, catalog: dict, *, full: bool = False) -> str:
    slug = d["slug"]
    parts, separate, saving = documents.package_offer(slug, catalog)
    if full:
        parts_html = "".join(
            f'<li><a href="/dokumenty/{e(part["slug"])}">{e(part["title"])}</a><span>{rub(part["price"])}</span></li>'
            for part in parts)
    else:
        parts_html = f'<li>{e(d["summary"].split(". ", 1)[0].rstrip("."))}.</li>'
    advantage = (f'<span class="dc-package-saving">Экономия {rub(saving)}</span>'
                 f'<span class="dc-package-separate">По отдельности {rub(separate)}</span>') if saving else ""
    question = documents.package_question(slug)
    action = '<a class="dc-btn" href="#anketa">Подготовить пакет</a>' if full else (
        f'<a class="dc-btn" href="/dokumenty/{e(slug)}">Открыть пакет</a>')
    title = 'В пакете' if full else documents.PACKAGE_LABELS[slug][0]
    return (f'<article class="dc-package"><h3>{title}</h3><ul>{parts_html}</ul>'
            f'<div class="dc-package-price"><strong>{rub(d["price"])}</strong>{advantage}</div>'
            '<p>Одна анкета. Два документа в одном файле Word.</p>'
            f'<div class="dc-package-actions">{action}<button type="button" class="dc-package-help" '
            f'data-helper-open="{e(question)}">Подсказка о пакете</button></div></article>')


def search_form(action: str, q: str, placeholder: str, label: str) -> str:
    return (f'<form class="dc-search" action="{action}" method="get" role="search">'
            f'<label class="sr-only" for="dc-q">{e(label)}</label>'
            f'<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>'
            f'<input id="dc-q" name="q" type="search" value="{e(q)}" placeholder="{e(placeholder)}" autocomplete="off" maxlength="200">'
            f'<button class="dc-btn" type="submit">Найти</button></form>')


# ---------------------------------------------------------------- /dokumenty

async def catalog_page(request: web.Request):
    # /dokumenty снова открывает каталог документов по анкете (просьба Gap 29.10.2026);
    # страница-презентация документов с нейросетью осталась на /dokumenty?ai=1

    q = request.query.get("q", "")[:200].strip()
    cat = request.query.get("cat", "")
    expand_packages = cat == "packages" and not q
    if cat == "packages":
        cat = ""
    docs = await documents.list_docs("client")
    by_slug = {d["slug"]: d for d in docs}
    prices = sorted({d["price"] for d in docs if d["price"] > 0})
    if q:
        shown, heading = docgen.search(q, docs), "Подходит к вашей ситуации"
    elif cat == "popular":
        shown, heading = [d for d in docs if d["popular"]], "Популярные документы"
    elif cat in documents.CATEGORY_NAMES:
        shown, heading = [d for d in docs if d["category"] == cat], documents.CATEGORY_NAMES[cat]
    else:
        shown, heading = docs, "Все документы"
    chips = [("", "Все"), ("popular", "Популярные")] + [(k, v) for k, v in documents.CATEGORIES
                                                        if any(d["category"] == k for d in docs)]
    count = {k: (len(docs) if not k else sum(1 for d in docs if (d["popular"] if k == "popular" else d["category"] == k))) for k, _ in chips}
    side = "".join(f'<li><a href="/dokumenty{"?cat=" + k if k else ""}"{CUR if (k == cat and not q) else ""}>{catalog_icon(k)}<span>{e(v)}</span><small>{count[k]}</small></a></li>'
                   for k, v in chips)
    grouped = ""
    if not q and not cat:  # без фильтра: разделы по 5 документов, остальное по ссылке
        for k, v in chips[1:]:
            part = [d for d in docs if (d["popular"] if k == "popular" else d["category"] == k)]
            more = (f'<a class="dc-more" href="/dokumenty?cat={k}">Ещё {len(part) - 5} {docgen.plural(len(part) - 5, ("документ", "документа", "документов"))}</a>'
                    if len(part) > 5 else "")
            grouped += (f'<section class="dc-group" aria-labelledby="dc-g-{k}"><div class="dc-group-head"><h3 id="dc-g-{k}">{e(v)}</h3>'
                        f'<span class="dc-group-n">{len(part)}</span></div>{doc_rows(part[:5])}{more}</section>')
    price_line = (f"Документ {rub(prices[0])}" if len(prices) == 1 else f"Готовый документ от {rub(prices[0])} до {rub(prices[-1])}") if prices else ""
    empty = ('<div class="dc-empty"><p><b>Готового документа под это описание нет.</b></p><p>Нейросеть может составить его по вашему описанию: '
             f'<a href="/dokumenty/ii?{urlencode({"t": q})}">составить с нейросетью</a>. Или попробуйте другие слова, например '
             '«не отдают долг по расписке».</p></div>')
    shown_slugs = {d["slug"] for d in shown}
    packages = [by_slug[slug] for slug in documents.PACKAGE_CONTENTS if slug in shown_slugs]
    featured = not q and not cat
    visible_packages = packages[:3] if featured else packages
    extra_packages = packages[len(visible_packages):]
    extra = (f'<details class="dc-package-more"{" open" if expand_packages else ""}>'
             f'<summary><span class="dc-show-packages">Показать все пакеты ({len(packages)})</span>'
             '<span class="dc-hide-packages">Свернуть пакеты</span></summary>'
             f'<div class="dc-package-grid">{"".join(package_panel(d, by_slug) for d in extra_packages)}</div></details>'
             if extra_packages else "")
    offers = (f'<section class="dc-packages" aria-labelledby="dc-packages-title">'
              f'<h2 id="dc-packages-title">Готовые пакеты</h2>'
              f'<div class="dc-package-grid">{"".join(package_panel(d, by_slug) for d in visible_packages)}</div>{extra}</section>') if packages else ""
    content = f"""
<div class="dc dc-v18 dc-catalog">
  <section class="dc-hero">
    <div class="dp-atmosphere" aria-hidden="true"><div class="dp-light dp-light-a"></div><div class="dp-light dp-light-b"></div><div class="dp-light dp-light-c"></div><div class="dp-veil"></div></div>
    <h1>Документы под вашу ситуацию</h1>
    <p class="dc-lead">Выберите документ или готовый пакет и ответьте на вопросы. Подготовим текст с вашими данными. Состав и стоимость видны заранее, оплата — после заполнения анкеты.</p>
    <div class="dc-hero-row">
      {search_form("/dokumenty#dc-h-list", q, "Опишите ситуацию", "Опишите ситуацию")}
    </div>
    <div class="dc-catalog-tools">
      {'<a href="#dc-packages-title">К готовым пакетам</a>' if packages else ''}
      <a href="#dc-sections">К разделам каталога</a>
      <button type="button" data-helper-open>Помогите выбрать документ</button>
    </div>
    {f'<p class="dc-price-note">{price_line}</p>' if price_line else ''}
    <div id="dc-draft"></div>
  </section>
  {offers}
  <div class="dc-cat">
    <nav class="dc-side" aria-labelledby="dc-sections"><details class="dc-side-panel" open>
      <summary id="dc-sections">Разделы каталога</summary><ul>{side}</ul>
    </details></nav>
    <section class="dc-main" aria-labelledby="dc-h-list">
      <div class="dc-sec-head"><h2 id="dc-h-list">{e(heading)}</h2><span class="dc-count" id="dc-count">{len(shown)} {docgen.plural(len(shown), ("документ", "документа", "документов"))}</span></div>
      <div class="{'dc-groups' if grouped else 'dc-list'}" id="dc-results">{grouped if grouped else (doc_rows(shown) if shown else empty)}</div>
    </section>
  </div>
  <section class="dc-sec dc-how" aria-labelledby="dc-h-how">
    <h2 id="dc-h-how">Как подготовить документы</h2>
    <ol class="dc-steps">
      <li><b>Выберите документ</b><span>Откройте подходящую ситуацию, посмотрите состав и стоимость документа или пакета.</span></li>
      <li><b>Ответьте на вопросы</b><span>Введите данные о сторонах, суммах и датах. Подсказки помогут заполнить анкету.</span></li>
      <li><b>Получите свой текст</b><span>Проверим данные и соберём текст. Оплатите и скачайте Word с памяткой, начало текста можно посмотреть до оплаты.</span></li>
    </ol>
    <p class="dc-small">Это проект документа, а не юридическая консультация. Если дело сложное или сумма большая, покажите документ юристу до подачи.</p>
  </section>
</div>"""
    title = (f"{q} — документы" if q else heading if cat else "Составить документ онлайн: претензии, иски, жалобы, договоры") + " · Лига-Документы"
    data = {"documents": [public_card(d) for d in docs], "categories": category_list(docs),
            "packages": [offer_data(by_slug[slug], by_slug) for slug in documents.PACKAGE_CONTENTS if slug in by_slug],
            "popular_count": sum(1 for d in docs if d["popular"])}
    return shell(request, title, "Нейросеть составит претензию, иск, жалобу, договор или расписку по вашим ответам на основе шаблона юриста: документ в Word и памятка со сроками и госпошлиной.",
                 "/dokumenty" + (("?" + urlencode({"cat": cat})) if cat and not q else ""), content,
                 data=data, noindex=bool(q), boot_path="/dokumenty")


# ---------------------------------------------------------------- поля анкеты
SUB = {"reg": ("reg_address", "Адрес регистрации", "text", "Город, улица, дом, квартира"),
       "phone": ("phone", "Телефон", "tel", "+7 900 000-00-00"), "email": ("email", "Почта", "email", ""),
       "passport": ("passport", "Паспорт: серия и номер", "text", "0000 000000"),
       "passport_issued": ("passport_issued", "Кем и когда выдан паспорт", "text", ""),
       "birth": ("birth_date", "Дата рождения", "date", "")}


PH0 = ' placeholder="0"'


def field_html(f: dict) -> str:
    k, typ, label = f["key"], f.get("type", "text"), f.get("label", f["key"])
    req = ' <span class="dc-req" aria-hidden="true">*</span>' if f.get("required") else ""
    hint = f'<span class="hint" id="h-{e(k)}">{e(f["hint"])}</span>' if f.get("hint") else ""
    desc = f' aria-describedby="h-{e(k)}"' if f.get("hint") else ""
    ph = f' placeholder="{e(f["placeholder"])}"' if f.get("placeholder") else ""
    rq = " required" if f.get("required") else ""
    default = f.get("default", "")
    default = "" if (not isinstance(default, str) or default.startswith("=") or default == "today") else default
    head = f'<h3 class="dc-form-sec">{e(f["section"])}</h3>' if f.get("section") else ""
    if typ == "person":
        subs = "".join(
            f'<div class="dc-sub"><label for="f-{e(k)}-{s}">{e(SUB[s][1])}</label>'
            f'<input id="f-{e(k)}-{s}" type="{SUB[s][2]}" data-person="{e(k)}" data-sub="{SUB[s][0]}" maxlength="300"'
            + (f' placeholder="{e(SUB[s][3])}"' if SUB[s][3] else "") + '></div>'
            for s in f.get("with", []) if s in SUB)
        return (f'{head}<fieldset class="field dc-person" data-f="{e(k)}"><legend>{e(label)}{req}</legend>{hint}'
                f'<div class="dc-sub"><label for="f-{e(k)}-name">Фамилия, имя, отчество</label>'
                f'<input id="f-{e(k)}-name" type="text" data-person="{e(k)}" data-sub="name" maxlength="200" autocomplete="off"{rq}'
                f' placeholder="{e(f.get("placeholder") or "Иванов Иван Иванович")}"></div>{subs}</fieldset>')
    if typ == "textarea":
        ctl = f'<textarea id="f-{e(k)}" data-key="{e(k)}" maxlength="4000" rows="4"{ph}{rq}{desc}>{e(default)}</textarea>'
    elif typ == "select":
        ctl = f'<select id="f-{e(k)}" data-key="{e(k)}"{rq}{desc}>' + "".join(
            f'<option{" selected" if o == default else ""}>{e(o)}</option>' for o in f.get("options", [])) + "</select>"
    elif typ == "check":
        return (f'{head}<div class="field" data-f="{e(k)}"><label class="check-row"><input type="checkbox" id="f-{e(k)}" data-key="{e(k)}"'
                f'{" checked" if f.get("default") else ""}><span>{e(label)}</span></label>{hint}</div>')
    elif typ == "date":
        ctl = f'<input id="f-{e(k)}" type="date" data-key="{e(k)}"{rq}{desc}>'
    elif typ == "money":
        ctl = (f'<span class="dc-money"><input id="f-{e(k)}" type="text" inputmode="decimal" data-key="{e(k)}" maxlength="20"'
               f'{ph or PH0}{rq}{desc} value="{e(default)}"><span aria-hidden="true">₽</span></span>')
    else:
        ctl = f'<input id="f-{e(k)}" type="text" data-key="{e(k)}" maxlength="400" value="{e(default)}"{ph}{rq}{desc}>'
    return f'{head}<div class="field" data-f="{e(k)}"><label for="f-{e(k)}">{e(label)}{req}</label>{hint}{ctl}</div>'


def analysis_html(a: dict) -> str:
    """Краткая аналитика: те же блоки рисует docs.js после каждого ответа."""
    out = []
    if a["steps"]:
        out.append('<h3>Что делать по шагам</h3><ol class="dc-list">' + "".join(f"<li>{e(s)}</li>" for s in a["steps"]) + "</ol>")
    if a["collect"]:
        out.append('<h3>Какие документы собрать</h3><ul class="dc-list dc-check">' + "".join(f"<li>{e(s)}</li>" for s in a["collect"]) + "</ul>")
    if a["deadlines"]:
        rows = []
        for d in a["deadlines"]:
            when = f'<b>{e(d["date"])}</b>' if d["date"] else e(d["span"])
            left = ""
            if d["left"] is not None:
                left = f' <span class="dc-left{" dc-late" if d["left"] < 0 else ""}">' + (
                    f'прошло {-d["left"]} {docgen.plural(-d["left"], ("день", "дня", "дней"))}' if d["left"] < 0 else
                    f'осталось {d["left"]} {docgen.plural(d["left"], ("день", "дня", "дней"))}') + "</span>"
            note = f'<small>{e(d["note"])}</small>' if d["note"] else ""
            rows.append(f'<li><span>{e(d["label"])}</span><span>{when}{left}</span>{note}</li>')
        out.append('<h3>Сроки</h3><ul class="dc-dl">' + "".join(rows) + "</ul>")
    if a["where"] or a["court"]:
        out.append("<h3>Куда подавать</h3>" + (f'<p>{e(a["where"])}</p>' if a["where"] else "") + (f'<p>{e(a["court"])}</p>' if a["court"] else ""))
    if a["duty"]:
        out.append(f'<h3>Госпошлина</h3><p>{e(a["duty"]["text"])}</p>' + (f'<p class="dc-small">{e(docgen.DUTY_NOTE)}</p>' if a["duty"].get("sum") else ""))
    if a["tips"]:
        out.append('<h3>Важно</h3><ul class="dc-list">' + "".join(f"<li>{e(s)}</li>" for s in a["tips"]) + "</ul>")
    return "".join(out)


def lawyer_cta(d: dict) -> str:
    return ""


# ---------------------------------------------------------------- /dokumenty/<адрес>
async def doc_page(request: web.Request):
    slug = request.match_info["slug"]
    d = await documents.get_doc(slug, "client")
    if not d:
        raise web.HTTPNotFound(text="Документ не найден")
    a = docgen.analysis(d, {})
    u = user(request)
    need = "".join(f"<li>{e(x)}</li>" for x in d["need"])
    faq = "".join(f'<details class="dc-faq"><summary>{e(x.get("q", ""))}</summary><p>{e(x.get("a", ""))}</p></details>' for x in d["faq"])
    fields = "".join(field_html(f) for f in d["fields"])
    privacy = config.privacy_link
    package = ""
    all_docs = await documents.list_docs("client")
    catalog = {item["slug"]: item for item in all_docs}
    if slug in documents.PACKAGE_CONTENTS:
        package = package_panel(d, catalog, full=True)
    content = f"""
<div class="dc">
  {crumbs([("Документы", "/dokumenty"), (d["category_name"], "/dokumenty?cat=" + d["category"]), (d["title"], "")])}
  <div class="dc-doc">
    <div class="dc-doc-main">
      <header class="dc-doc-head">
        <span class="dc-ic dc-ic-big">{icon(d["category"], 28)}</span>
        <div><h1>{e(d["title"])}</h1><p class="dc-lead">{e(d["summary"])}</p>
        {f'<p class="dc-art">{e(d["articles"])}</p>' if d["articles"] else ''}</div>
      </header>
      {f'<section class="dc-block"><h2>Когда нужен этот документ</h2><p>{e(d["when_text"])}</p></section>' if d["when_text"] else ''}
      {f'<section class="dc-block"><h2>Что понадобится для анкеты</h2><ul class="dc-list dc-check">{need}</ul></section>' if need else ''}
      <section class="dc-block dc-form-wrap" id="anketa" aria-labelledby="dc-h-form">
        <h2 id="dc-h-form">Анкета</h2>
        <p class="dc-ai-intro"><b>Заполните данные по вашей ситуации.</b> Проверим ответы и подскажем, какие данные нужно дополнить или исправить.</p>
        <p class="dc-small" id="dc-form-note">Поля со звёздочкой обязательны. Остальные можно оставить пустыми: в документе на их месте будет линия, впишете от руки. Ответы сохраняются в этом браузере, пока вы не оформите документ.</p>
        <form class="dc-form" id="dc-form" novalidate>
          {fields}
          <h3 class="dc-form-sec">Куда прислать документ</h3>
          <div class="field" data-f="email"><label for="f-email">Почта <span class="dc-req" aria-hidden="true">*</span></label>
            <span class="hint" id="h-email">Пришлём ссылку на документ и чек об оплате.</span>
            <input id="f-email" type="email" autocomplete="email" maxlength="200" aria-describedby="h-email" value="{e(u["email"] if u else "")}" required></div>
          <div class="field" data-f="agree"><label class="check-row"><input type="checkbox" id="f-agree"><span>Принимаю условия <a href="/dokumenty/oferta" target="_blank">договора-оферты</a></span></label></div>
          <div class="field" data-f="consent"><label class="check-row"><input type="checkbox" id="f-consent"><span>Даю <a href="/soglasie" target="_blank">согласие</a> на обработку персональных данных по <a href="{e(privacy)}" target="_blank" rel="noopener">политике</a>, в том числе на передачу ответов без личных данных сервису нейросети</span></label></div>
          <div class="dc-assist" id="dc-assist">
            <div class="dc-assist-head"><span class="dc-assist-ic" aria-hidden="true"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 11l2 2 4-4"/><path d="M5 4h10l4 4v12H5z"/><path d="M15 4v4h4"/></svg></span>
              <div><b>Проверка анкеты</b><p id="dc-assist-text" aria-live="polite">Проверим обязательные поля, даты и суммы. Если найдутся пропуски или противоречия, покажем подсказки рядом с полями.</p></div></div>
            <button class="dc-btn dc-btn-line" type="button" id="dc-check">Проверить анкету</button>
            <ul class="dc-assist-list" id="dc-assist-list" hidden></ul>
          </div>
          <button class="dc-btn dc-btn-big" type="submit" id="dc-submit">Посмотреть документ</button>
          <p class="dc-small dc-center">Сначала проверим данные. Оплата {rub(d["price"])} — после заполнения анкеты.</p>
        </form>
        <noscript><p class="notice bad">Чтобы заполнить анкету, включите JavaScript в браузере.</p></noscript>
      </section>
      {f'<section class="dc-block"><h2>Частые вопросы</h2>{faq}</section>' if faq else ''}
    </div>
    <aside class="dc-doc-side" aria-label="Цена и памятка">
      {package or f'<div class="dc-price-box"><span class="dc-small">Документ под вашу ситуацию</span><b>{rub(d["price"])}</b><a class="dc-btn" href="#anketa">Составить документ</a><span class="dc-small">Заполним шаблон вашими данными. В комплекте Word и памятка.</span></div>'}
      <section class="dc-analysis" aria-labelledby="dc-h-an"><h2 id="dc-h-an">Краткая аналитика по делу</h2>
        <p class="dc-small" id="dc-an-note">Сроки и госпошлина пересчитываются по вашим ответам.</p>
        <div id="dc-analysis">{analysis_html(a)}</div></section>
      <div class="dc-cta-lawyer ai-cta"><b>Ситуация не совсем такая?</b><p>Опишите её своими словами — нейросеть составит черновик на основе этого документа.</p><a class="dc-btn dc-btn-line" href="/dokumenty/ii?base={e(d["slug"])}">Составить с нейросетью</a></div>
      {lawyer_cta(d)}
    </aside>
  </div>
</div>"""
    if d['slug'].startswith('paket-'):
        content = content.replace('Когда нужен этот документ', 'Когда пригодится пакет').replace('Куда прислать документ', 'Куда прислать пакет').replace('Документ под вашу ситуацию', 'Готовый пакет под вашу ситуацию').replace('Составить документ', 'Подготовить пакет').replace('Посмотреть документ', 'Посмотреть пакет')
    related = [item for item in all_docs if item["category"] == d["category"] and item["slug"] != slug and item["slug"] not in documents.PACKAGE_CONTENTS]
    related.sort(key=lambda item: not item["popular"])
    data = {"doc": dict(public_card(d), articles=d["articles"], when_text=d["when_text"], need=d["need"], faq=d["faq"],
                        fields=d["fields"], is_package=slug in documents.PACKAGE_CONTENTS),
            "analysis": a, "package": offer_data(d, catalog) if slug in documents.PACKAGE_CONTENTS else None,
            "email": u["email"] if u else "", "privacy_url": privacy, "keep_days": config.doc_keep_days,
            "related": [public_card(item) for item in related[:3]]}
    return shell(request, f"{d['title']} — составить онлайн · Лига-Документы", d["summary"][:200] or d["title"], f"/dokumenty/{d['slug']}",
                 content, data=data, noindex=request.path.endswith("/anketa"), boot_path=f"/dokumenty/{d['slug']}")


# ---------------------------------------------------------------- /dokumenty/zakaz/<номер>
STATUS = {"new": "Ожидает оплаты", "pending": "Проверяем оплату", "paid": "Оплачен", "free": "Готов",
          "canceled": "Оплата отменена", "refunded": "Деньги возвращены"}


async def order_page(request: web.Request):
    try:
        o = await documents.order_for(request, request.match_info["id"])
    except Exception:  # noqa: BLE001 — неверная ссылка: показываем понятную страницу, а не ошибку
        content = ('<div class="dc"><div class="dc-empty dc-narrow"><h1>Заказ не найден</h1><p>Откройте ссылку из письма целиком '
                   'или войдите в кабинет, если оформляли документ после входа.</p><p><a class="dc-btn" href="/dokumenty">К документам</a></p></div></div>')
        return shell(request, "Заказ не найден · Лига-Документы", "Заказ документа", "/dokumenty", content,
                     data={"order": None, "token": "", "notes": [], "notes_locked": 0, "memo": None}, noindex=True, status=404)
    d = await documents.get_doc(o["slug"], "client", published=False) or {"slug": o["slug"], "guide": {}, "spec": ""}
    pub = documents.order_public(o, with_text=True)
    values = json.loads(o["values_json"] or "{}")
    token = request.query.get("t", "")
    paid = pub["paid"]
    if o["wiped"]:
        body = '<div class="dc-empty"><p><b>Срок хранения документа истёк.</b></p><p>Ответы анкеты и текст удалены. Оформите документ заново.</p></div>'
    else:
        hidden = "".join('<p class="dc-ghost"></p>' for _ in range(min(pub.get("hidden", 0), 14)))
        lock = ("" if paid else f'<div class="dc-lock"><b>Ещё {pub.get("hidden", 0)} {docgen.plural(pub.get("hidden", 0), ("абзац", "абзаца", "абзацев"))} откроются после оплаты</b></div>')
        body = f'<div class="dc-paper" id="dc-paper">{pub.get("preview", "")}{"" if paid else hidden}</div>{lock}'
    if paid:
        actions = (f'<a class="dc-btn dc-btn-big" href="/dokumenty/zakaz/{e(o["id"])}/docx?t={e(token)}" id="dc-download">Скачать Word</a>'
                   f'<a class="dc-btn dc-btn-line" href="/dokumenty/zakaz/{e(o["id"])}/pdf?t={e(token)}">Скачать PDF</a>'
                   '<button class="dc-btn dc-btn-line" type="button" id="dc-print">Распечатать</button>')
    elif o["status"] == "pending":
        actions = ('<p class="dc-wait" id="dc-wait" role="status">Проверяем оплату… Страница обновится сама.</p>'
                   f'<button class="dc-btn dc-btn-big" type="button" id="dc-pay">Оплатить {rub(o["amount"])}</button>')
    elif o["status"] in ("new", "canceled"):
        actions = f'<button class="dc-btn dc-btn-big" type="button" id="dc-pay">Оплатить {rub(o["amount"])}</button>'
    else:
        actions = ""
    edit = ("" if o["wiped"] or o["status"] in ("refunded",) else
            f'<a class="dc-btn dc-btn-line" href="/dokumenty/{e(o["slug"])}?order={e(o["id"])}&amp;t={e(token)}#anketa">Изменить ответы</a>')
    days = max(0, (o["expires_at"] - db.now()) // 86400)
    memo = analysis_html(docgen.analysis(d, values)) if not o["wiped"] else ""
    # замечания нейросети — часть оплаченного документа: до оплаты видно только, что они есть
    note_list = [x for x in (o["ai_notes"] or "").split("\n") if x] if not o["wiped"] else []
    notes = ("".join(f"<li>{e(x)}</li>" for x in note_list) if paid else
             (f'<li>{len(note_list)} {docgen.plural(len(note_list), ("замечание", "замечания", "замечаний"))} к вашей ситуации откроются после оплаты.</li>' if note_list else ""))
    content = f"""
<div class="dc">
  {crumbs([("Документы", "/dokumenty"), (o["title"], "/dokumenty/" + o["slug"]), ("Заказ", "")])}
  <div class="dc-doc">
    <div class="dc-doc-main">
      <header class="dc-order-head"><h1>{e(o["title"])}</h1><span class="dc-status dc-st-{e(o["status"])}">{e(STATUS.get(o["status"], o["status"]))}</span></header>
      {f'<p class="dc-small dc-ai-made">Текст составлен нейросетью ({e(o["ai_model"])}) по шаблону юристов и вашим ответам. Проверьте факты, суммы и даты.</p>' if o["ai_model"] and not o["wiped"] else ''}
      {'<p class="notice dc-test">Учебная оплата: деньги не списываются.</p>' if pub["test"] and not paid else ''}
      {body}
    </div>
    <aside class="dc-doc-side">
      <div class="dc-price-box">{f'<span class="dc-small">К оплате</span><b>{rub(o["amount"])}</b>' if not paid else '<b class="dc-ok">Документ готов</b>'}
        {actions}{edit}
        <span class="dc-small">{f"Документ хранится ещё {days} {docgen.plural(days, ('день', 'дня', 'дней'))}, затем ответы и текст удаляются." if not o["wiped"] else ""}</span></div>
      {f'<section class="dc-analysis dc-ai-notes"><h2>Замечания юриста-нейросети</h2><ul class="dc-list">{notes}</ul></section>' if notes else ''}
      {f'<section class="dc-analysis"><h2>Памятка по вашему делу</h2>{memo}</section>' if memo else ''}
      {lawyer_cta(d)}
    </aside>
  </div>
</div>"""
    data = {"order": dict(pub, is_package=o["slug"] in documents.PACKAGE_CONTENTS, ai_model=o["ai_model"] or "", days=days, can_edit=not o["wiped"] and o["status"] not in ("refunded", "canceled")),
            "token": token or (o["token"] if user(request) and o["user_id"] == user(request)["id"] else ""),
            "notes": note_list if paid else [], "notes_locked": 0 if paid else len(note_list),
            "memo": docgen.analysis(d, values) if not o["wiped"] else None}
    return shell(request, f"Заказ: {o['title']} · Лига-Документы", "Заказ документа", f"/dokumenty/zakaz/{o['id']}", content, data=data, noindex=True,
                 boot_path=f"/dokumenty/zakaz/{o['id']}" + (f"?t={token}" if token else ""))


async def order_docx(request: web.Request):
    try:
        return await documents.order_docx(request)
    except documents.ApiError:
        raise web.HTTPNotFound(text="Заказ не найден")


async def order_pdf(request: web.Request):
    try:
        return await documents.order_pdf(request)
    except documents.ApiError:
        raise web.HTTPNotFound(text="Заказ не найден")


async def my_page(request: web.Request):
    raise web.HTTPFound("/me" if user(request) else "/login")


# Страницы, которые целиком рисует приложение: вход, кабинет, панель. Сервер отдаёт только оболочку.
APP_PAGES = {"/login": "Вход в кабинет", "/register": "Регистрация", "/forgot": "Восстановление пароля", "/reset": "Новый пароль",
             "/me": "Кабинет", "/security": "Безопасность и данные", "/admin": "Панель"}


async def app_page(request: web.Request):
    root = "/" + request.path.strip("/").split("/", 1)[0]
    name = APP_PAGES.get(root, "Лига-Документы")
    return shell(request, f"{name} · Лига-Документы", name, request.path, f"<h1>{e(name)}</h1><noscript><p>Эта страница работает с включённым JavaScript.</p></noscript>",
                 page="app", noindex=True)


NOT_FOUND = ('<h1>Такой страницы нет</h1><p>Возможно, документ сняли с публикации или в адресе опечатка. '
             '<a href="/dokumenty">Открыть каталог</a> или <a href="/">перейти на главную</a>.</p>')


@web.middleware
async def not_found_page(request: web.Request, handler):
    """Понятная страница 404 вместо голого текста. API и файлы отвечают как раньше."""
    try:
        return await handler(request)
    except web.HTTPNotFound:
        if request.method != "GET" or request.path.startswith(("/api/", "/static/", "/health/", "/billing/")) or request.path.endswith(("/docx", "/pdf")):
            raise
        return shell(request, "Страница не найдена · Лига-Документы", "Страница не найдена", request.path, NOT_FOUND,
                     page="notfound", noindex=True, status=404)


async def offer_page(request: web.Request):
    content = f"""<div class="dc dc-narrow dc-text">{crumbs([("Документы", "/dokumenty"), ("Договор-оферта", "")])}
{legal_docs.oferta_html()}
<p><a href="/privacy">Политика обработки персональных данных</a> · <a href="/soglasie">Согласие на обработку данных</a> · <a href="/usloviya">Пользовательское соглашение</a></p>
</div>"""
    return shell(request, "Договор-оферта · Лига-Документы", "Условия подготовки документов на Лига-Документы: цена, подписка, отказ и возврат денег", "/dokumenty/oferta", content, page="legal")



# ---------------------------------------------------------------- калькуляторы
CALCS = {
    "gosposhlina": {
        "name": "Калькулятор госпошлины в суд",
        "title": "Калькулятор госпошлины в суд общей юрисдикции",
        "desc": "Рассчитайте госпошлину по иску, судебному приказу, иску потребителя или разводу. Ответ сразу, без регистрации.",
        "docs": ("/dokumenty?cat=v-sud", "Исковые заявления"),
        "html": """<p>Государственная пошлина зависит от цены иска и вида требования. Калькулятор считает пошлину для гражданина в суде общей юрисдикции по главе 25.3 Налогового кодекса.</p>
<h2>Как считается пошлина</h2>
<ul><li>По имущественному иску (долг, ущерб, взыскание) пошлина растёт со сложением ставок по шкале: до 100 000 ₽ платится 4 000 ₽, дальше добавляются проценты с суммы сверх 100 000 ₽.</li>
<li>За заявление о судебном приказе платится половина пошлины по иску на ту же сумму.</li>
<li>Потребитель не платит пошлину по иску до 1 000 000 ₽ (ст. 333.36 НК РФ).</li>
<li>За неимущественное требование платится 3 000 ₽, за расторжение брака 5 000 ₽.</li></ul>
<h2>Что важно знать</h2>
<p>Пошлину платят до подачи иска и прикладывают к нему платёжный документ. Если суд удовлетворит иск, проигравшая сторона возместит ваши расходы на пошлину. Для арбитражного суда и для организаций ставки другие, калькулятор их не считает.</p>""",
    },
    "neustoyka": {
        "name": "Калькулятор неустойки",
        "title": "Калькулятор неустойки по договору и по закону о защите прав потребителей",
        "desc": "Посчитайте неустойку за просрочку: по проценту из договора или 0,5% в день по закону о защите прав потребителей.",
        "docs": ("/dokumenty?cat=pretenzii", "Претензии"),
        "html": """<p>Неустойка — штраф за просрочку, который растёт с каждым днём. Укажите сумму, даты и основание: калькулятор сразу покажет итог и сколько дней вошло в расчёт.</p>
<h2>Основания</h2>
<ul><li><b>По договору.</b> Процент за каждый день берётся из договора. Если в договоре есть предел неустойки, укажите его в процентах от суммы.</li>
<li><b>По закону о защите прав потребителей.</b> За нарушение срока передачи товара или выполнения работы неустойка составляет 0,5% цены в день и не может превышать цену (ст. 23, 28 закона).</li></ul>
<h2>Как считаются дни</h2>
<p>Первый и последний день просрочки входят в расчёт. Суд может уменьшить явно несоразмерную неустойку по ст. 333 ГК РФ, если ответчик попросит об этом.</p>""",
    },
    "procenty-395": {
        "name": "Калькулятор процентов по ст. 395 ГК РФ",
        "title": "Калькулятор процентов по статье 395 ГК РФ за чужие деньги",
        "desc": "Проценты за пользование чужими деньгами по ключевой ставке Банка России с учётом смены ставки и частичных оплат.",
        "docs": ("/dokumenty?q=вернуть+долг", "Документы о возврате долга"),
        "html": """<p>Статья 395 ГК РФ даёт право требовать проценты, если деньги не вернули вовремя. Размер процентов считается по ключевой ставке Банка России, которая действовала в каждый период просрочки.</p>
<h2>Как работает расчёт</h2>
<ul><li>Просрочка делится на участки: ставка меняется на заседаниях Банка России, а год считается за 365 или 366 дней.</li>
<li>Частичная оплата уменьшает долг со следующего дня, проценты на оплаченную часть больше не идут.</li>
<li>Оба конца периода входят в расчёт. С 1 апреля по 1 октября 2022 года для отдельных должников действовал мораторий: если он касается вашего случая, этот период не считается.</li></ul>
<h2>Куда это приложить</h2>
<p>Расчёт процентов добавляют в претензию и в исковое заявление: так должнику и суду видно, откуда взялась сумма.</p>""",
    },
}


async def calc_index(request: web.Request):
    items = "".join(f'<li><a href="/kalkulyatory/{k}">{e(v["name"])}</a> — {e(v["desc"])}</li>' for k, v in CALCS.items())
    content = (f'<div class="dc dc-narrow dc-text">{crumbs([("Главная", "/"), ("Калькуляторы", "")])}<h1>Калькуляторы для споров и документов</h1>'
               f'<p>Бесплатно, без регистрации. Расчёт можно приложить к претензии или иску.</p><ul>{items}</ul></div>')
    data = {"slug": "", "items": [{"slug": k, "name": v["name"], "desc": v["desc"]} for k, v in CALCS.items()]}
    return shell(request, "Калькуляторы: госпошлина, неустойка, проценты по ст. 395 · Лига-Документы",
                 "Бесплатные калькуляторы: госпошлина в суд, неустойка и проценты по статье 395 ГК РФ.", "/kalkulyatory", content, data=data, page="calc")


async def calc_page(request: web.Request):
    slug = request.match_info["slug"]
    c = CALCS.get(slug)
    if not c:
        raise web.HTTPNotFound()
    content = (f'<div class="dc dc-narrow dc-text">{crumbs([("Главная", "/"), ("Калькуляторы", "/kalkulyatory"), (c["name"], "")])}'
               f'<h1>{e(c["title"])}</h1>{c["html"]}<p><a href="{e(c["docs"][0])}">{e(c["docs"][1])}</a></p></div>')
    data = {"slug": slug, "name": c["name"], "title": c["title"], "html": c["html"], "docs": {"to": c["docs"][0], "label": c["docs"][1]}}
    return shell(request, f'{c["name"]} · Лига-Документы', c["desc"], f"/kalkulyatory/{slug}", content, data=data, page="calc")

# ---------------------------------------------------------------- для поисковиков
async def sitemap(request: web.Request):
    urls = ["/", "/o-servise", "/kalkulyatory"] + [f"/kalkulyatory/{k}" for k in CALCS] + ["/dokumenty", "/dokumenty/ii", "/dokumenty/oferta", "/privacy", "/soglasie", "/cookie", "/usloviya"]
    urls += [f"/dokumenty?cat={k}" for k, _ in documents.CATEGORIES]
    urls += [f"/dokumenty/{d['slug']}" for d in await documents.list_docs("client")]
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
           + "".join(f"  <url><loc>{html.escape(config.site_url + u)}</loc></url>\n" for u in urls) + "</urlset>\n")
    return web.Response(text=xml, content_type="application/xml", headers={"Cache-Control": "no-cache"})


async def robots(request: web.Request):
    return web.Response(text=f"User-agent: *\nDisallow: /api/\nDisallow: /dokumenty/zakaz/\nDisallow: /dokumenty/moi\n"
                             f"Disallow: /billing/\nSitemap: {config.site_url}/sitemap.xml\n", content_type="text/plain")


def setup(app: web.Application):
    r = app.router
    r.add_get("/kalkulyatory", calc_index)
    r.add_get("/kalkulyatory/", calc_index)
    r.add_get("/kalkulyatory/{slug:[a-z0-9-]{1,40}}", calc_page)
    r.add_get("/dokumenty", catalog_page)
    r.add_get("/dokumenty/", catalog_page)
    r.add_get("/dokumenty/oferta", offer_page)
    r.add_get("/dokumenty/moi", my_page)
    r.add_get(r"/dokumenty/zakaz/{id:[0-9a-f-]{36}}", order_page)
    r.add_get(r"/dokumenty/zakaz/{id:[0-9a-f-]{36}}/docx", order_docx)
    r.add_get(r"/dokumenty/zakaz/{id:[0-9a-f-]{36}}/pdf", order_pdf)
    r.add_get(r"/dokumenty/{slug:[a-z0-9-]{1,90}}", doc_page)
    r.add_get(r"/dokumenty/{slug:[a-z0-9-]{1,90}}/anketa", doc_page)
    for path in APP_PAGES:
        r.add_get(path, app_page)
    r.add_get("/admin/{tail:.*}", app_page)
    r.add_get("/sitemap.xml", sitemap)
    r.add_get("/robots.txt", robots)
