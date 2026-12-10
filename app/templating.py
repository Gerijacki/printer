"""Plantilles amb variables: Jinja2 en sandbox aplicat als camps de text de cada bloc."""
from __future__ import annotations

import copy
import re
from datetime import date, datetime
from typing import Any

from jinja2 import StrictUndefined, UndefinedError
from jinja2 import TemplateError as JinjaError
from jinja2.sandbox import SandboxedEnvironment, SecurityError
from pydantic import TypeAdapter, ValidationError

from .models import Block

BLOCK_TYPES = {"text", "columns", "line", "qr", "barcode", "image", "feed", "cut", "drawer", "repeat"}
MAX_REPEAT = 200
MAX_BLOCKS = 300
_adapter = TypeAdapter(list[Block])


class TemplateError(ValueError):
    pass


def money(value: Any, currency: str = "€", decimals: int = 2) -> str:
    n = float(value)
    s = f"{n:,.{decimals}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{s} {currency}".strip()


def fdate(value: Any, fmt: str = "%d/%m/%Y %H:%M") -> str:
    if value in (None, "", "now"):
        return datetime.now().strftime(fmt)
    if isinstance(value, (datetime, date)):
        return value.strftime(fmt)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).strftime(fmt)
    except ValueError as exc:
        raise TemplateError(f"Data no vàlida: {value!r}") from exc


def pad(value: Any, width: int, align: str = "left", fill: str = " ") -> str:
    s = str(value)
    return {"left": s.ljust, "right": s.rjust, "center": s.center}[align](width, fill)[:width]


class _Sandbox(SandboxedEnvironment):
    """Sandbox que a més limita les operacions que poden gastar memòria (`'a' * 10**9`)."""

    intercepted_binops = frozenset({"*", "**", "+"})

    def call_binop(self, context, operator, left, right):  # noqa: ANN001
        if operator == "**":
            raise SecurityError("L'operador ** no està permès")
        if operator == "*":
            for seq, n in ((left, right), (right, left)):
                if isinstance(seq, (str, list, tuple, bytes)) and isinstance(n, int) and len(seq) * max(n, 0) > 5000:
                    raise SecurityError("Resultat massa gran")
        return super().call_binop(context, operator, left, right)


_env = _Sandbox(undefined=StrictUndefined, autoescape=False, trim_blocks=True, lstrip_blocks=True)
_env.filters.update(money=money, date=fdate, pad=pad)
# Per a les condicions `if`, una variable absent compta com a falsa (no és un error)
_loose = _Sandbox(autoescape=False)
_loose.filters.update(money=money, date=fdate, pad=pad)


def _render_str(s: str, ctx: dict) -> str:
    if "{{" not in s and "{%" not in s:
        return s
    try:
        return _env.from_string(s).render(**ctx)
    except UndefinedError as exc:
        raise TemplateError(f"Variable no definida: {exc.message}") from exc
    except SecurityError as exc:
        raise TemplateError(f"Expressió no permesa: {exc}") from exc
    except JinjaError as exc:
        raise TemplateError(f"Error de plantilla: {exc}") from exc


def _eval(expr: str, ctx: dict, strict: bool = True) -> Any:
    try:
        env = _env if strict else _loose
        return env.compile_expression(expr, undefined_to_none=not strict)(**ctx)
    except UndefinedError as exc:
        raise TemplateError(f"Variable no definida: {exc.message}") from exc
    except SecurityError as exc:
        raise TemplateError(f"Expressió no permesa: {exc}") from exc
    except JinjaError as exc:
        raise TemplateError(f"Expressió no vàlida «{expr}»: {exc}") from exc


def _walk(blocks: list[dict], ctx: dict, out: list[dict], depth: int = 0) -> None:
    if depth > 4:
        raise TemplateError("Massa nivells de repeat")
    for raw in blocks:
        if not isinstance(raw, dict) or raw.get("type") not in BLOCK_TYPES:
            raise TemplateError(f"Bloc desconegut: {raw.get('type') if isinstance(raw, dict) else raw!r}")
        if raw.get("if") is not None and not _eval(str(raw["if"]), ctx, strict=False):
            continue
        if raw["type"] == "repeat":
            items = _eval(str(raw.get("items", "")), ctx)
            if items is None:
                items = []
            if not isinstance(items, (list, tuple)):
                raise TemplateError(f"«{raw.get('items')}» ha de ser una llista")
            if len(items) > MAX_REPEAT:
                raise TemplateError(f"Massa elements a repeat (màx. {MAX_REPEAT})")
            name = str(raw.get("as") or "item")
            for i, it in enumerate(items):
                loop = {"index": i + 1, "index0": i, "first": i == 0, "last": i == len(items) - 1,
                        "length": len(items)}
                _walk(raw.get("blocks", []), {**ctx, name: it, "loop": loop}, out, depth + 1)
        else:
            b = copy.deepcopy(raw)
            b.pop("if", None)
            for k, v in b.items():
                if isinstance(v, str) and not (b["type"] == "image" and k == "data"):
                    b[k] = _render_str(v, ctx)
            out.append(b)
        if len(out) > MAX_BLOCKS:
            raise TemplateError(f"El tiquet resultant té massa blocs (màx. {MAX_BLOCKS})")


def _coerce(b: dict) -> dict:
    """Els camps numèrics d'una plantilla poden ser «{{ n }}»: es converteixen a int després de renderitzar."""
    for k in ("width", "height", "size", "lines", "pin", "underline", "threshold", "width_pct", "feed"):
        v = b.get(k)
        if isinstance(v, str) and re.fullmatch(r"-?\d+", v.strip()):
            b[k] = int(v)
    for k in ("bold", "invert", "wrap", "native"):
        v = b.get(k)
        if isinstance(v, str) and v.strip().lower() in {"true", "false"}:
            b[k] = v.strip().lower() == "true"
    return b


def resolve(blocks: list[dict], data: dict | None = None) -> list[Block]:
    """Aplica les dades a la plantilla i retorna blocs validats, llestos per renderitzar."""
    out: list[dict] = []
    _walk(blocks, dict(data or {}), out)
    if not out:
        raise TemplateError("La plantilla no genera cap bloc amb aquestes dades")
    try:
        return _adapter.validate_python([_coerce(b) for b in out])
    except ValidationError as exc:
        e = exc.errors()[0]
        raise TemplateError(f"Bloc {e['loc'][0] + 1 if e['loc'] else '?'}: {e['msg']} ({'.'.join(map(str, e['loc'][1:]))})") from exc


def validate_structure(blocks: list[dict]) -> None:
    def check(bs: list, depth=0):
        if depth > 4:
            raise TemplateError("Massa nivells de repeat")
        for b in bs:
            if not isinstance(b, dict) or b.get("type") not in BLOCK_TYPES:
                raise TemplateError(f"Bloc desconegut: {b.get('type') if isinstance(b, dict) else b!r}")
            if b["type"] == "repeat":
                check(b.get("blocks", []), depth + 1)

    check(blocks)
