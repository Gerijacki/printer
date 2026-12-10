"""Transport cap a la impressora (USB / fitxer / dummy) i cua de treballs persistent."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import socket
import threading
import time
import urllib.request
import uuid
from dataclasses import dataclass, field
from urllib.parse import urlparse

from .config import Settings
from .db import DB, now

log = logging.getLogger("printer.link")
CHUNK = 4096
MAX_STORED_BYTES = 4_000_000  # per poder reimprimir


class PrinterError(RuntimeError):
    pass


# ------------------------------------------------------------------- transport
def discover_usb(vid: int | None, pid: int | None) -> tuple[int, int] | None:
    """Retorna (vid, pid) de la impressora USB o None si no es troba."""
    import usb.core

    if vid is not None and pid is not None:
        return (vid, pid) if usb.core.find(idVendor=vid, idProduct=pid) else None
    for dev in usb.core.find(find_all=True) or []:
        try:
            for cfg in dev:
                for intf in cfg:
                    if intf.bInterfaceClass == 7:  # classe "Printer"
                        return dev.idVendor, dev.idProduct
        except Exception:
            continue
    return None


class PrinterLink:
    def __init__(self, s: Settings) -> None:
        self.s = s
        self._lock = threading.Lock()
        self._dev = None
        self.dummy_log: list[bytes] = []
        self.dummy_hw: dict | None = None  # per simular estat als tests
        self.last_error: str | None = None

    # -- internals
    def _open(self) -> None:
        if self.s.mode == "file":
            self._dev = open(self.s.file_path, "wb", buffering=0)
            return
        from escpos.printer import Usb

        ident = discover_usb(self.s.vid, self.s.pid)
        if not ident:
            raise PrinterError("No s'ha trobat cap impressora USB")
        kwargs = {}
        if self.s.in_ep is not None:
            kwargs["in_ep"] = self.s.in_ep
        if self.s.out_ep is not None:
            kwargs["out_ep"] = self.s.out_ep
        self._dev = Usb(ident[0], ident[1], timeout=self.s.usb_timeout_ms, **kwargs)
        log.info("Impressora USB oberta %04x:%04x", *ident)

    def _close_quiet(self) -> None:
        dev, self._dev = self._dev, None
        if dev is None:
            return
        try:
            dev.close()
        except Exception:
            pass

    def _send(self, data: bytes) -> None:
        if self.s.mode == "file":
            self._dev.write(data)
            return
        for i in range(0, len(data), CHUNK):
            self._dev._raw(data[i : i + CHUNK])

    # -- API pública
    def write(self, data: bytes) -> None:
        with self._lock:
            if self.s.mode == "dummy":
                self.dummy_log.append(data)
                return
            for attempt in (1, 2):  # un segon intent després de reobrir
                try:
                    if self._dev is None:
                        self._open()
                    self._send(data)
                    self.last_error = None
                    return
                except Exception as exc:
                    self._close_quiet()
                    self.last_error = str(exc) or exc.__class__.__name__
                    log.warning("Error d'escriptura (intent %d): %s", attempt, self.last_error)
                    if attempt == 2:
                        raise PrinterError(self.last_error) from exc

    def hw_status(self) -> dict | None:
        """Estat real via DLE EOT (paper/tapa). None si no es pot llegir o la impressora està ocupada."""
        if self.s.mode == "dummy":
            return self.dummy_hw
        if self.s.mode != "usb":
            return None
        if not self._lock.acquire(blocking=False):
            return None  # imprimint
        try:
            if self._dev is None:
                self._open()
            dev = self._dev.device
            in_ep = self._dev.in_ep

            def ask(n: int) -> int | None:
                self._dev._raw(bytes([0x10, 0x04, n]))
                try:
                    data = dev.read(in_ep, 16, timeout=400)
                except Exception:
                    return None
                return data[0] if len(data) else None

            offline, paper = ask(2), ask(4)
            if offline is None and paper is None:
                return None
            out: dict = {"paper": "unknown", "cover": None}
            if paper is not None:
                out["paper"] = "out" if paper & 0x60 else "low" if paper & 0x0C else "ok"
            if offline is not None:
                out["cover"] = bool(offline & 0x04)
                if offline & 0x20 and out["paper"] != "out":
                    out["paper"] = "out"
            return out
        except Exception as exc:
            log.debug("hw_status no disponible: %s", exc)
            return None
        finally:
            self._lock.release()

    def probe(self) -> dict:
        info = {"mode": self.s.mode, "connected": False, "vid": None, "pid": None,
                "error": self.last_error}
        try:
            if self.s.mode == "dummy":
                info["connected"] = True
            elif self.s.mode == "file":
                info["connected"] = os.path.exists(self.s.file_path)
                info["device"] = self.s.file_path
            else:
                ident = discover_usb(self.s.vid, self.s.pid)
                if ident:
                    info.update(connected=True, vid=f"{ident[0]:04x}", pid=f"{ident[1]:04x}")
        except Exception as exc:  # p.ex. libusb absent
            info["error"] = str(exc)
        if info["connected"]:
            info["hw"] = self.hw_status()
        return info

    def close(self) -> None:
        with self._lock:
            self._close_quiet()


# ------------------------------------------------------------------------ jobs
@dataclass
class Job:
    id: str
    kind: str
    title: str
    status: str  # queued | printing | done | error
    created: str
    finished: str | None = None
    error: str | None = None
    size: int = 0
    reprintable: bool = False
    key_name: str | None = None
    callback_url: str | None = None
    data: bytes | None = field(default=None, repr=False)  # només mentre està a la cua
    done: asyncio.Event = field(default_factory=asyncio.Event, repr=False)

    def public(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title": self.title, "status": self.status,
                "created": self.created, "finished": self.finished, "error": self.error,
                "size": self.size, "reprintable": self.reprintable, "key": self.key_name}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):  # un callback no ha de seguir redireccions (evita SSRF)
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def callback_host_ok(url: str, s: Settings) -> bool:
    """Bloqueja destinacions internes (SSRF) tret que s'hagin permès explícitament."""
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return False
    if host in s.callback_allowed_hosts or s.callback_allow_private:
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            return False
    return True


def _send_callback(url: str, secret: str, payload: dict, s: Settings) -> None:
    if not callback_host_ok(url, s):
        log.warning("Callback bloquejat (destinació no pública): %s", urlparse(url).netloc)
        return
    body = json.dumps(payload).encode()
    sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest() if secret else ""
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "X-Signature": f"sha256={sig}",
        "User-Agent": "thermal-print-service"})
    try:
        _opener.open(req, timeout=5).read(1024)
    except Exception as exc:
        log.warning("Callback %s ha fallat: %s", urlparse(url).netloc, exc)


def valid_callback(url: str | None) -> bool:
    if not url:
        return True
    u = urlparse(url)
    return u.scheme in {"http", "https"} and bool(u.netloc) and len(url) <= 500


class JobManager:
    def __init__(self, link: PrinterLink, s: Settings, db: DB) -> None:
        self.link = link
        self.s = s
        self.db = db
        self._cache: dict[str, Job] = {}
        self._queue: asyncio.Queue[Job] = None  # type: ignore[assignment]
        self._subs: set[asyncio.Queue] = set()
        self._worker: asyncio.Task | None = None
        self._poller: asyncio.Task | None = None
        self._last_probe: dict = {}
        self.started = time.time()
        self.stats = {"printed": 0, "errors": 0, "bytes": 0}

    # -- cicle de vida
    async def start(self) -> None:
        self._queue = asyncio.Queue(maxsize=100)
        self._last_probe = {}
        # Reencua el que quedava pendent d'abans d'un reinici
        for r in self.db.jobs_pending():
            job = Job(id=r["id"], kind=r["kind"], title=r["title"], status="queued", created=r["created"],
                      size=r["size"], key_name=r["key_name"], callback_url=r["callback_url"],
                      data=r["data"], reprintable=r["data"] is not None)
            if job.data is None:
                self.db.job_update(job.id, status="error", error="perdut en reiniciar", finished=now())
                continue
            self.db.job_update(job.id, status="queued")
            self._cache[job.id] = job
            self._queue.put_nowait(job)
            log.info("Treball %s represa després de reiniciar", job.id)
        self._worker = asyncio.create_task(self._work())
        self._poller = asyncio.create_task(self._poll())

    async def stop(self) -> None:
        for t in (self._worker, self._poller):
            if t:
                t.cancel()
        await asyncio.to_thread(self.link.close)

    # -- enviament
    async def submit(self, kind: str, title: str, data: bytes, *, key_name: str | None = None,
                     callback_url: str | None = None) -> Job:
        hw = (self._last_probe or {}).get("hw") or {}
        if self.s.status_guard and (hw.get("paper") == "out" or hw.get("cover")):
            raise PrinterError("Impressora sense paper o amb la tapa oberta")
        job = Job(id=uuid.uuid4().hex[:8], kind=kind, title=title, status="queued", created=now(),
                  size=len(data), key_name=key_name, callback_url=callback_url, data=data,
                  reprintable=len(data) <= MAX_STORED_BYTES)
        if self._queue.full():
            raise PrinterError("Cua d'impressió plena")
        await asyncio.to_thread(self.db.job_insert, job.public() | {"callback_url": callback_url,
                                "key_name": key_name}, data if job.reprintable else None)
        self._cache[job.id] = job
        self._queue.put_nowait(job)
        self._publish()
        return job

    async def _work(self) -> None:
        while True:
            job = await self._queue.get()
            job.status = "printing"
            await asyncio.to_thread(self.db.job_update, job.id, status="printing")
            self._publish()
            try:
                await asyncio.to_thread(self.link.write, job.data)
                job.status = "done"
                self.stats["printed"] += 1
                self.stats["bytes"] += job.size
            except Exception as exc:
                job.status = "error"
                job.error = str(exc)
                self.stats["errors"] += 1
            job.finished = now()
            await asyncio.to_thread(self.db.job_update, job.id, status=job.status, error=job.error,
                                    finished=job.finished)
            await asyncio.to_thread(self.db.jobs_prune, self.s.jobs_keep)
            job.data = None
            self._cache.pop(job.id, None)
            job.done.set()
            self._publish()
            if job.callback_url:
                asyncio.create_task(asyncio.to_thread(
                    _send_callback, job.callback_url, self.s.callback_secret, job.public(), self.s))

    async def _poll(self) -> None:
        while True:
            try:
                info = await asyncio.to_thread(self.link.probe)
                # Si la impressora està ocupada no podem llegir l'estat: conserva l'últim conegut
                if info.get("connected") and info.get("hw") is None:
                    info["hw"] = (self._last_probe or {}).get("hw")
                if info != self._last_probe:
                    self._last_probe = info
                    self._publish()
            except Exception:
                log.exception("Error al sondejar la impressora")
            await asyncio.sleep(3)

    # -- consulta
    def recent(self, limit: int = 30) -> list[Job]:
        out = []
        for r in self.db.jobs_recent(limit):
            j = self._cache.get(r["id"]) or Job(
                id=r["id"], kind=r["kind"], title=r["title"], status=r["status"], created=r["created"],
                finished=r["finished"], error=r["error"], size=r["size"], key_name=r["key_name"],
                reprintable=bool(r["has_data"]))
            out.append(j)
        return out

    def get(self, job_id: str) -> Job | None:
        return next((j for j in self.recent(self.s.jobs_keep) if j.id == job_id), None)

    def job_bytes(self, job_id: str) -> bytes | None:
        return self.db.job_data(job_id)

    # -- estat i SSE
    def snapshot(self) -> dict:
        return {
            "printer": self._last_probe or {"mode": self.s.mode, "connected": False},
            "queue": self._queue.qsize() if self._queue else 0,
            "jobs": [j.public() for j in self.recent(30)],
        }

    def _publish(self) -> None:
        snap = self.snapshot()
        for q in list(self._subs):
            try:
                q.put_nowait(snap)
            except asyncio.QueueFull:
                pass

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=20)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)
