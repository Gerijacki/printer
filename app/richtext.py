"""Contingut ric → blocs/imatges: Markdown (blocs natius), HTML (WeasyPrint) i PDF (pypdfium2)."""
from __future__ import annotations

import base64
import io
import re

from markdown_it import MarkdownIt
from PIL import Image, ImageOps

from .config import Settings
from .models import (ColumnsBlock, CutBlock, FeedBlock, ImageBlock, LineBlock, TextBlock)
from .render import RenderError, wrap_line, wrap_text

_md = MarkdownIt("commonmark").enable("table").enable("strikethrough")
_NUM = re.compile(r"^[\s+\-–]*[\d.,]+\s*(€|%|\$|£)?\s*$")


# --------------------------------------------------------------------- Markdown
def _inline(tok) -> tuple[str, list[str], bool]:
    """Text pla d'un token inline, imatges data: trobades i si tot el text és negreta."""
    out: list[str] = []
    images: list[str] = []
    strong_depth = 0
    plain = True
    link_href: list[str | None] = []
    for c in tok.children or []:
        t = c.type
        if t == "text":
            out.append(c.content)
            plain = plain and strong_depth > 0
        elif t == "code_inline":
            out.append(c.content)
            plain = False
        elif t == "softbreak":
            out.append(" ")
        elif t == "hardbreak":
            out.append("\n")
        elif t == "strong_open":
            strong_depth += 1
        elif t == "strong_close":
            strong_depth -= 1
        elif t == "link_open":
            link_href.append(c.attrGet("href"))
        elif t == "link_close":
            href = link_href.pop() if link_href else None
            shown = "".join(out)
            if href and href not in shown and not href.startswith("#"):
                out.append(f" ({href})")
        elif t == "image":
            src = c.attrGet("src") or ""
            if src.startswith("data:image/"):
                images.append(src)
            elif c.content:
                out.append(f"[{c.content}]")
    return "".join(out), images, bool(out) and plain and strong_depth == 0


def _table_lines(rows: list[list[str]], cols: int) -> list[str]:
    n = max(len(r) for r in rows)
    rows = [r + [""] * (n - len(r)) for r in rows]
    gap = 1
    avail = cols - gap * (n - 1)
    nat = [max(len(r[i]) for r in rows) for i in range(n)]
    widths = nat[:]
    while sum(widths) > avail:
        i = widths.index(max(widths))
        widths[i] -= 1
        if widths[i] < 3:
            raise RenderError("Taula massa ampla per al paper")
    numeric = [all(_NUM.match(r[i]) or not r[i] for r in rows[1:]) and len(rows) > 1 for i in range(n)]
    lines: list[str] = []
    for ri, r in enumerate(rows):
        wrapped = [wrap_line(c, widths[i]) or [""] for i, c in enumerate(r)]
        for k in range(max(len(w) for w in wrapped)):
            parts = []
            for i, w in enumerate(wrapped):
                cell = w[k] if k < len(w) else ""
                parts.append(cell.rjust(widths[i]) if numeric[i] else cell.ljust(widths[i]))
            lines.append((" " * gap).join(parts).rstrip())
    return lines


def markdown_to_blocks(md: str, s: Settings) -> list:
    tokens = _md.parse(md)
    blocks: list = []
    cols, cols_b = s.cols, s.cols_b

    def gap():
        if blocks and not isinstance(blocks[-1], FeedBlock):
            blocks.append(FeedBlock(lines=1))

    def text(t: str, **kw):
        kw.setdefault("wrap", True)
        blocks.append(TextBlock(text=t, **kw))

    def walk(i: int, end: int, indent: int, quote: bool, list_stack: list) -> None:
        while i < end:
            tk = tokens[i]
            t = tk.type
            if t == "heading_open":
                level = int(tk.tag[1])
                content, imgs, _ = _inline(tokens[i + 1])
                gap()
                if level == 1:
                    text(content, bold=True, width=2, height=2)
                elif level == 2:
                    text(content, bold=True, width=2)
                elif level == 3:
                    text(content, bold=True, underline=1)
                else:
                    text(content, bold=True)
                i += 3
            elif t == "paragraph_open":
                content, imgs, strong = _inline(tokens[i + 1])
                prefix = "> " if quote else ""
                for im in imgs:
                    blocks.append(ImageBlock(data=im, dither="threshold"))
                if content.strip():
                    if list_stack:
                        marker = list_stack[-1]["marker"]()
                        pad = "  " * (len(list_stack) - 1)
                        first, rest = pad + marker, pad + " " * len(marker)
                        body = wrap_text(content, cols - len(first))
                        lines = [(first if k == 0 else rest) + ln for k, ln in enumerate(body)]
                        blocks.append(TextBlock(text="\n".join(lines), wrap=False))
                    else:
                        if prefix:
                            lines = [prefix + ln for ln in wrap_text(content, cols - len(prefix))]
                            blocks.append(TextBlock(text="\n".join(lines), wrap=False))
                        else:
                            text(content, bold=strong)
                        if not quote:
                            gap()
                i += 3
            elif t in ("bullet_list_open", "ordered_list_open"):
                close = _find_close(i)
                counter = [int(tk.attrGet("start") or 1) - 1]

                def marker(c=counter, ordered=(t == "ordered_list_open")):
                    c[0] += 1
                    return f"{c[0]}. " if ordered else "- "

                walk(i + 1, close, indent, quote, list_stack + [{"marker": marker}])
                if not list_stack:
                    gap()
                i = close + 1
            elif t == "list_item_open":
                i += 1
            elif t == "list_item_close":
                i += 1
            elif t == "blockquote_open":
                close = _find_close(i)
                walk(i + 1, close, indent, True, list_stack)
                gap()
                i = close + 1
            elif t == "hr":
                blocks.append(LineBlock(char="-"))
                i += 1
            elif t in ("fence", "code_block"):
                code = tk.content.rstrip("\n")
                lines = [seg for ln in code.split("\n") for seg in ([ln[k:k + cols_b] for k in range(0, len(ln), cols_b)] or [""])]
                blocks.append(TextBlock(text="\n".join(lines), font="b", wrap=False))
                gap()
                i += 1
            elif t == "table_open":
                close = _find_close(i)
                rows: list[list[str]] = []
                head_rows = 0
                j = i + 1
                while j < close:
                    if tokens[j].type == "tr_open":
                        cells = []
                        j += 1
                        while tokens[j].type != "tr_close":
                            if tokens[j].type in ("th_open", "td_open"):
                                cells.append(_inline(tokens[j + 1])[0].strip())
                                j += 3
                            else:
                                j += 1
                        rows.append(cells)
                    elif tokens[j].type == "thead_close":
                        head_rows = len(rows)
                    j += 1
                if rows:
                    lines = _table_lines(rows, cols)
                    hn = 0
                    # el cap pot ocupar diverses línies si hi ha text embolcallat
                    hdr_len = len(_table_lines(rows[:1], cols)) if head_rows else 0
                    if hdr_len:
                        blocks.append(TextBlock(text="\n".join(lines[:hdr_len]), bold=True, wrap=False))
                        blocks.append(LineBlock(char="-"))
                        lines = lines[hdr_len:]
                    if lines:
                        blocks.append(TextBlock(text="\n".join(lines), wrap=False))
                    gap()
                i = close + 1
            else:
                i += 1

    def _find_close(i: int) -> int:
        depth = 0
        for j in range(i, len(tokens)):
            if tokens[j].nesting == 1:
                depth += 1
            elif tokens[j].nesting == -1:
                depth -= 1
                if depth == 0:
                    return j
        return len(tokens) - 1

    walk(0, len(tokens), 0, False, [])
    while blocks and isinstance(blocks[-1], FeedBlock):
        blocks.pop()
    if not blocks:
        raise RenderError("El Markdown no té contingut imprimible")
    return blocks


# ------------------------------------------------------------------ HTML / PDF
def _check_height(h: int, s: Settings) -> None:
    max_px = int(s.max_print_height_mm * 203 / 25.4)
    if h > max_px:
        raise RenderError(f"El document és massa llarg ({h * 25.4 / 203:.0f} mm; màxim {s.max_print_height_mm} mm)")


def _trim(img: Image.Image) -> Image.Image:
    box = ImageOps.invert(img.convert("L")).getbbox()
    return img.crop((0, 0, img.width, min(img.height, box[3] + 8))) if box else img.crop((0, 0, img.width, 8))


def html_to_image(html: str, s: Settings) -> Image.Image:
    """HTML+CSS → imatge de `dots` d'ample. 1 px CSS = 1 punt d'impressora."""
    try:
        from weasyprint import HTML
    except Exception as exc:  # llibreries natives absents
        raise RenderError("El renderitzat HTML no està disponible en aquest entorn") from exc
    import pypdfium2 as pdfium

    w = s.dots
    css = f"<style>@page {{ size: {w}px 4000px; margin: 0 }} html,body {{ margin:0; padding:0; background:#fff }} " \
          f"body {{ width:{w}px; font-family: sans-serif; font-size: 22px }}</style>"
    try:
        pdf_bytes = HTML(string=css + html, base_url=None, url_fetcher=_no_fetch).write_pdf()
    except Exception as exc:
        raise RenderError(f"HTML no vàlid: {exc}") from exc
    doc = pdfium.PdfDocument(pdf_bytes)
    pages = []
    for p in list(doc)[:6]:
        pages.append(p.render(scale=96 / 72).to_pil().convert("RGB"))
    pages = [pg.resize((w, round(pg.height * w / pg.width))) if pg.width != w else pg for pg in pages]
    if len(pages) > 1 and not ImageOps.invert(pages[-1].convert("L")).getbbox():
        pages.pop()
    img = Image.new("RGB", (w, sum(p.height for p in pages)), "white")
    y = 0
    for p in pages:
        img.paste(p, (0, y))
        y += p.height
    img = _trim(img)
    _check_height(img.height, s)
    return img


def _no_fetch(url: str, *a, **k):
    """Només data: URLs; evita SSRF i lectura de fitxers locals des de l'HTML."""
    if url.startswith("data:"):
        from weasyprint.urls import default_url_fetcher
        return default_url_fetcher(url)
    raise ValueError("Només es permeten recursos data: dins l'HTML")


def parse_pages(spec: str | None, total: int) -> list[int]:
    if not spec:
        return list(range(total))
    out: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            if "-" in part:
                a, b = part.split("-", 1)
                rng = range(int(a) - 1, int(b))
            else:
                rng = [int(part) - 1]
        except ValueError as exc:
            raise RenderError(f"Rang de pàgines no vàlid: {spec!r}") from exc
        out.extend(i for i in rng if 0 <= i < total)
    if not out:
        raise RenderError("Cap pàgina seleccionada")
    return out[:20]


def pdf_to_images(data: bytes, pages: str | None, s: Settings) -> list[Image.Image]:
    import pypdfium2 as pdfium

    try:
        doc = pdfium.PdfDocument(data)
    except Exception as exc:
        raise RenderError(f"PDF no vàlid: {exc}") from exc
    idx = parse_pages(pages, len(doc))
    imgs: list[Image.Image] = []
    total_h = 0
    for i in idx:
        page = doc[i]
        scale = s.dots / page.get_width()
        im = page.render(scale=scale).to_pil().convert("RGB")
        im = _trim(im)
        total_h += im.height
        _check_height(total_h, s)
        imgs.append(im)
    return imgs


def to_data_url(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def raster_blocks(images: list[Image.Image], dither: str, threshold: int, cut_between: bool = False) -> list:
    blocks: list = []
    for n, im in enumerate(images):
        blocks.append(ImageBlock(data=to_data_url(im), width_pct=100, dither=dither, threshold=threshold))
        if cut_between and n < len(images) - 1:
            blocks.append(CutBlock())
    return blocks
