"""Показывает на сайте документы из папки legal-documents: файл Word остаётся единственным источником текста.

Адрес и почта подставляются из настроек. Остальное незаполненное в [скобках] выделяется на странице,
а проверка готовности к запуску (app.py) не пропускает такие документы в production."""
import html
import pathlib
import re
import zipfile

from config import config
import oferta

FOLDER = pathlib.Path(__file__).parent / "legal-documents"
PUBLIC = ("01-politika.docx", "02-soglasie.docx", "04-cookie.docx")
_PARA = re.compile(r"<w:tbl>.*?</w:tbl>|<w:p(?: [^>]*)?>(?:(?!</w:p>).)*</w:p>", re.S)
_cache: dict = {}


def _text(xml: str) -> str:
    return html.unescape("".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", xml)))


def _blocks(name: str) -> list:
    path = FOLDER / name
    stamp = path.stat().st_mtime_ns
    if _cache.get(name, (None,))[0] != stamp:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8")
        blocks = []
        for m in _PARA.finditer(xml[xml.index("<w:body>"):]):
            part = m.group(0)
            if part.startswith("<w:tbl>"):
                rows = [[_text(c) for c in re.findall(r"<w:tc>.*?</w:tc>", row, re.S)] for row in re.findall(r"<w:tr(?: [^>]*)?>.*?</w:tr>", part, re.S)]
                blocks.append(("table", rows))
            elif _text(part).strip():
                bold = "<w:b/>" in part
                blocks.append(("h" if bold else "p", _text(part).strip()))
        _cache[name] = (stamp, blocks)
    return _cache[name][1]


def _fill(text: str) -> str:
    """Подставляет реквизиты из настроек и экранирует текст, незаполненное выделяет."""
    if config.operator_address:
        text = text.replace("[адрес]", config.operator_address).replace("[адрес: OPERATOR_ADDRESS]", config.operator_address)
    if config.privacy_contact:
        text = text.replace("[e-mail для обращений]", config.privacy_contact)
    return re.sub(r"(\[[^\]]+\])", r"<mark>\1</mark>", html.escape(text, quote=False))


def _table(rows: list) -> str:
    head = "".join(f"<th>{_fill(c)}</th>" for c in rows[0])
    body = "".join("<tr>" + "".join(f"<td>{_fill(c)}</td>" for c in row) + "</tr>" for row in rows[1:])
    return f'<div class="legal-table"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _render(blocks: list) -> str:
    out = []
    for kind, value in blocks:
        if kind == "table":
            out.append(_table(value))
        elif not out and kind in ("h", "title"):
            out.append(f"<h1>{_fill(value.capitalize())}</h1>")
        elif kind in ("sub",):
            out.append(f'<p class="dc-small">{_fill(value)}</p>')
        elif kind == "h":
            out.append(f"<h2>{_fill(value)}</h2>")
        elif value.startswith("_____") or value == "Индивидуальный предприниматель":
            continue  # строка подписи есть только в файле
        else:
            out.append(f"<p>{_fill(value)}</p>")
    return "\n".join(out)


def page_html(name: str) -> str:
    blocks = _blocks(name)
    # Вторая строка документа — редакция: на странице она идёт мелким текстом.
    blocks = [(kind if i != 1 or kind != "p" else "sub", value) for i, (kind, value) in enumerate(blocks)]
    return _render(blocks)


def oferta_html() -> str:
    return _render(oferta.blocks())


def unfilled() -> list[str]:
    """Что осталось незаполненным в опубликованных документах и оферте."""
    texts = [v for kind, v in oferta.blocks() if kind != "table"]
    for name in PUBLIC:
        for kind, value in _blocks(name):
            texts += [c for row in value for c in row] if kind == "table" else [value]
    found: set[str] = set()
    for text in texts:
        found.update(re.findall(r"\[[^\]]+\]", re.sub(r"</?mark>", "", _fill(text))))
    return sorted(found)
