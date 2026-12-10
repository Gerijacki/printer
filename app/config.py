"""Configuració del microservei, llegida de variables d'entorn."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _str(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _int(name: str, default: int) -> int:
    raw = _str(name)
    return int(raw) if raw else default


def _hex(name: str) -> int | None:
    raw = _str(name)
    return int(raw, 16) if raw else None


@dataclass(frozen=True)
class Settings:
    mode: str  # usb | file | dummy
    vid: int | None
    pid: int | None
    file_path: str
    api_key: str
    codepage: str
    cols: int  # columnes de la font A
    cols_b: int  # columnes de la font B
    dots: int  # punts per línia (amplada d'imatge)
    feed_before_cut: int
    usb_timeout_ms: int
    in_ep: int | None
    out_ep: int | None
    rate_limit_per_min: int
    max_body_mb: int
    history_size: int
    db_path: str
    status_guard: bool
    allow_query_key: bool
    callback_secret: str
    max_print_height_mm: int
    jobs_keep: int
    cors_origins: list[str]
    callback_allow_private: bool = False
    callback_allowed_hosts: tuple[str, ...] = ()
    auth_fail_limit: int = 10


def load_settings() -> Settings:
    mode = _str("PRINTER_MODE", "usb").lower()
    if mode not in {"usb", "file", "dummy"}:
        raise ValueError("PRINTER_MODE ha de ser usb, file o dummy")
    cors = [o.strip() for o in _str("CORS_ORIGINS", "*").split(",") if o.strip()]
    return Settings(
        mode=mode,
        vid=_hex("PRINTER_VID"),
        pid=_hex("PRINTER_PID"),
        file_path=_str("PRINTER_DEVICE", "/dev/usb/lp0"),
        api_key=_str("API_KEY"),
        codepage=_str("CODEPAGE", "CP858"),
        cols=_int("PRINTER_COLS", 48),
        cols_b=_int("PRINTER_COLS_B", 64),
        dots=_int("PRINTER_DOTS", 576),
        feed_before_cut=_int("FEED_BEFORE_CUT", 4),
        usb_timeout_ms=_int("USB_TIMEOUT_MS", 10000),
        in_ep=_hex("PRINTER_IN_EP"),
        out_ep=_hex("PRINTER_OUT_EP"),
        rate_limit_per_min=_int("RATE_LIMIT_PER_MIN", 120),
        max_body_mb=_int("MAX_BODY_MB", 12),
        history_size=_int("HISTORY_SIZE", 40),
        db_path=_str("DB_PATH", os.path.join(_str("DATA_DIR", "./data"), "printer.db")),
        status_guard=_str("STATUS_GUARD", "0") in {"1", "true", "yes"},
        allow_query_key=_str("ALLOW_QUERY_KEY", "0") in {"1", "true", "yes"},
        callback_secret=_str("CALLBACK_SECRET") or _str("API_KEY"),
        max_print_height_mm=_int("MAX_PRINT_HEIGHT_MM", 600),
        jobs_keep=_int("JOBS_KEEP", 300),
        cors_origins=cors,
        callback_allow_private=_str("CALLBACK_ALLOW_PRIVATE", "0") in {"1", "true", "yes"},
        callback_allowed_hosts=tuple(h.strip().lower() for h in _str("CALLBACK_ALLOWED_HOSTS").split(",") if h.strip()),
        auth_fail_limit=_int("AUTH_FAIL_LIMIT_PER_MIN", 10),
    )
