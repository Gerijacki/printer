"""Converteix blocs de ticket en bytes ESC/POS.

Es genera sempre amb una impressora `Dummy` de python-escpos i després s'envien
els bytes pel transport real: així el mateix codi serveix per USB, fitxer,
tests i reimpressions.
"""
from __future__ import annotations

import base64
import binascii
import io
import logging

import qrcode
from escpos.printer import Dummy
from PIL import Image, ImageOps

from .config import Settings
from .models import (
    BarcodeBlock,
    Block,
    ColumnsBlock,
    CutBlock,
    DrawerBlock,
    FeedBlock,
    ImageBlock,
    LineBlock,
    QRBlock,
    TextBlock,
)

log = logging.getLogger("printer.render")

QR_EC = {"L": qrcode.constants.ERROR_CORRECT_L, "M": qrcode.constants.ERROR_CORRECT_M,
         "Q": qrcode.constants.ERROR_CORRECT_Q, "H": qrcode.constants.ERROR_CORRECT_H}


class RenderError(ValueError):
    """Contingut que no es pot convertir a ESC/POS (error de l'usuari)."""


# ---------------------------------------------------------------- text helpers
def wrap_line(line: str, cols: int) -> list[str]:
    """Word-wrap golut. El mateix algorisme existeix a static/js/preview.js."""
    if len(line) <= cols:
        return [line]
    out: list[str] = []
    cur = ""
    for word in line.split(" "):
        while len(word) > cols:
            if cur:
                out.append(cur)
                cur = ""
            out.append(word[:cols])
            word = word[cols:]
        if not cur:
            cur = word
        elif len(cur) + 1 + len(word) <= cols:
            cur += " " + word
        else:
            out.append(cur)
            cur = word
    out.append(cur)
    return out


def wrap_text(text: str, cols: int) -> list[str]:
    lines: list[str] = []
    for para in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        lines.extend(wrap_line(para, cols))
    return lines


def columns_line(left: str, right: str, fill: str, cols: int) -> str:
    room = cols - len(right) - 1
    if len(left) > room:
        left = left[: max(room, 0)]
    gap = max(cols - len(left) - len(right), 0)
    return left + fill * gap + right


def _cols(s: Settings, font: str, width: int) -> int:
    return max((s.cols_b if font == "b" else s.cols) // width, 1)


# --------------------------------------------------------------- image helpers
def decode_image(data: str) -> Image.Image:
    if data.startswith("data:"):
        data = data.split(",", 1)[-1]
    try:
        raw = base64.b64decode(data, validate=False)
        img = Image.open(io.BytesIO(raw))
        img.load()
    except (binascii.Error, OSError, ValueError) as exc:
        raise RenderError(f"Imatge no vàlida: {exc}") from exc
    if img.width * img.height > 40_000_000:
        raise RenderError("Imatge massa gran")
    return img


def to_canvas(img: Image.Image, s: Settings, *, width_pct: int = 100, dither: str = "floyd",
              threshold: int = 128, align: str = "center", invert: bool = False,
              pre_dithered: bool = False) -> Image.Image:
    """Escala, passa a blanc/negre i col·loca la imatge en un llenç de `dots` d'ample."""
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        img = img.convert("RGBA")
        bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
        img = Image.alpha_composite(bg, img)
    gray = img.convert("L")
    target_w = max(8, s.dots * width_pct // 100)
    if gray.width != target_w:
        ratio = target_w / gray.width
        gray = gray.resize((target_w, max(1, round(gray.height * ratio))), Image.LANCZOS)
    if invert:
        gray = ImageOps.invert(gray)
    if pre_dithered:
        bw = gray.convert("1", dither=Image.Dither.NONE)
    elif dither == "threshold":
        bw = gray.point(lambda v: 255 if v > threshold else 0).convert("1", dither=Image.Dither.NONE)
    else:
        bw = gray.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
    canvas = Image.new("1", (s.dots, bw.height), 1)
    x = {"left": 0, "center": (s.dots - bw.width) // 2, "right": s.dots - bw.width}[align]
    canvas.paste(bw, (max(x, 0), 0))
    return canvas


def make_qr_image(data: str, size: int, ec: str, s: Settings) -> Image.Image:
    qr = qrcode.QRCode(error_correction=QR_EC[ec], box_size=size, border=1)
    qr.add_data(data)
    try:
        qr.make(fit=True)
    except Exception as exc:  # dades massa llargues
        raise RenderError(f"QR no vàlid: {exc}") from exc
    img = qr.make_image(fill_color="black", back_color="white").convert("L")
    if img.width > s.dots:
        img = img.resize((s.dots, s.dots), Image.NEAREST)
    return img


# ---------------------------------------------------------------------- blocks
def _text(p: Dummy, b: TextBlock, s: Settings) -> None:
    cols = _cols(s, b.font, b.width)
    lines = wrap_text(b.text, cols) if b.wrap else b.text.split("\n")
    p.set_with_default(align=b.align, font=b.font, bold=b.bold, underline=b.underline,
                       width=b.width, height=b.height, invert=b.invert, custom_size=True)
    p.text("\n".join(lines) + "\n")
    p.set_with_default()


def _columns(p: Dummy, b: ColumnsBlock, s: Settings) -> None:
    cols = _cols(s, b.font, b.width)
    p.set_with_default(font=b.font, bold=b.bold, width=b.width, height=b.height, custom_size=True)
    p.text(columns_line(b.left, b.right, b.fill, cols) + "\n")
    p.set_with_default()


def _line(p: Dummy, b: LineBlock, s: Settings) -> None:
    p.set_with_default(font=b.font)
    p.text(b.char * _cols(s, b.font, 1) + "\n")
    p.set_with_default()


def _print_image(p: Dummy, canvas: Image.Image) -> None:
    p.image(canvas, impl="bitImageRaster", center=False)


def _qr(p: Dummy, b: QRBlock, s: Settings) -> None:
    if b.native:
        p.set_with_default(align=b.align)
        p.qr(b.data, ec={"L": 0, "M": 1, "Q": 2, "H": 3}[b.ec], size=min(b.size, 16), native=True)
        p.set_with_default()
        return
    img = make_qr_image(b.data, b.size, b.ec, s)
    x = {"left": 0, "center": (s.dots - img.width) // 2, "right": s.dots - img.width}[b.align]
    canvas = Image.new("1", (s.dots, img.height), 1)
    canvas.paste(img.convert("1", dither=Image.Dither.NONE), (max(x, 0), 0))
    _print_image(p, canvas)


def _barcode(p: Dummy, b: BarcodeBlock, s: Settings) -> None:
    code = b.data
    if b.kind == "CODE128" and not code.startswith("{"):
        code = "{B" + code
    p.set_with_default(align=b.align)
    try:
        p.barcode(code, b.kind, height=b.height, width=b.width, pos=b.text_pos,
                  align_ct=(b.align == "center"), check=True)
    except Exception as exc:
        raise RenderError(f"Codi de barres no vàlid per {b.kind}: {exc}") from exc
    p.set_with_default()


def _image(p: Dummy, b: ImageBlock, s: Settings) -> None:
    canvas = to_canvas(decode_image(b.data), s, width_pct=b.width_pct, dither=b.dither,
                       threshold=b.threshold, align=b.align, invert=b.invert)
    _print_image(p, canvas)


def _feed(p: Dummy, b: FeedBlock, s: Settings) -> None:
    p._raw(b"\n" * b.lines)


def _cut(p: Dummy, b: CutBlock, s: Settings) -> None:
    feed = s.feed_before_cut if b.feed is None else b.feed
    if feed:
        p._raw(b"\n" * feed)
    p.cut(mode="FULL" if b.mode == "full" else "PART", feed=False)


def _drawer(p: Dummy, b: DrawerBlock, s: Settings) -> None:
    p.cashdraw(b.pin)


_HANDLERS = {
    "text": _text, "columns": _columns, "line": _line, "qr": _qr, "barcode": _barcode,
    "image": _image, "feed": _feed, "cut": _cut, "drawer": _drawer,
}


def new_printer(s: Settings) -> Dummy:
    p = Dummy()
    p._raw(b"\x1b@")  # ESC @ — reinicia la impressora
    cp = s.codepage.upper()
    if cp != "AUTO":
        try:
            p.charcode(cp)
        except Exception:
            log.warning("Codepage %s no disponible al perfil; s'usa AUTO", cp)
    return p


def render_blocks(blocks: list[Block], s: Settings, *, final_cut: bool = False) -> bytes:
    p = new_printer(s)
    for b in blocks:
        _HANDLERS[b.type](p, b, s)
    if final_cut and not (blocks and blocks[-1].type == "cut"):
        _cut(p, CutBlock(), s)
    return p.output


def summarize(blocks: list[Block]) -> str:
    """Títol curt per a l'historial."""
    for b in blocks:
        if isinstance(b, TextBlock) and b.text.strip():
            return b.text.strip().splitlines()[0][:60]
        if isinstance(b, ColumnsBlock) and (b.left or b.right):
            return f"{b.left} {b.right}".strip()[:60]
    kinds = [b.type for b in blocks if b.type not in {"feed", "cut"}]
    return ", ".join(dict.fromkeys(kinds))[:60] or "tiquet"
