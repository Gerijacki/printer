"""API FastAPI + dashboard estàtic per a la impressora tèrmica."""
from __future__ import annotations

import asyncio
import base64
import binascii
import io
import json
import logging
import re
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import render, richtext, templating
from .auth import TICKET_TTL, Auth, Principal
from .config import Settings, load_settings
from .db import DB
from .models import (
    BarcodeBlock,
    ColumnsBlock,
    CutBlock,
    CutRequest,
    DrawerBlock,
    DrawerRequest,
    FeedBlock,
    FeedRequest,
    HtmlRequest,
    ImageBlock,
    ImageRequest,
    KeyIn,
    LineBlock,
    MarkdownRequest,
    QRBlock,
    RawRequest,
    ReceiptRequest,
    TemplateIn,
    TemplatePreview,
    TemplatePrint,
    TextBlock,
    TextRequest,
)
from .printer import JobManager, PrinterError, PrinterLink, valid_callback

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("printer")

_SECRET_QS = re.compile(r'([?&](?:key|ticket)=)[^&\s"]+')


class _RedactAccess(logging.Filter):
    """Amaga key=/ticket= a l'access log d'uvicorn."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(_SECRET_QS.sub(r"\1***", a) if isinstance(a, str) else a for a in record.args)
        return True


logging.getLogger("uvicorn.access").addFilter(_RedactAccess())

VERSION = "2.0.0"
STATIC = Path(__file__).parent / "static"
settings: Settings = load_settings()
if not settings.api_key and settings.mode != "dummy":
    raise SystemExit("API_KEY és obligatòria (defineix-la a l'entorn o a .env)")
db = DB(settings.db_path)
link = PrinterLink(settings)
jobs = JobManager(link, settings, db)
auth = Auth(settings, db)
READ, PRINT, ADMIN, ANY = auth.need("read"), auth.need("print"), auth.need("admin"), auth.need(None)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await jobs.start()
    log.info("Servei iniciat — mode=%s, db=%s", settings.mode, settings.db_path)
    yield
    await jobs.stop()


app = FastAPI(title="Thermal Print Service", version=VERSION, lifespan=lifespan,
              description="Plataforma d'impressió per a impressores tèrmiques ESC/POS (Iggual TP7001 / TP Easy 80). "
                          "Autenticació: capçalera `X-API-Key` (o `Authorization: Bearer`).")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"],
                   allow_headers=["*"], allow_credentials=False)


@app.middleware("http")
async def limit_body(request: Request, call_next):
    length = request.headers.get("content-length")
    limit = settings.max_body_mb * 1024 * 1024
    if length and length.isdigit() and int(length) > limit:
        return JSONResponse({"detail": "Petició massa gran"}, status_code=413)
    if request.method in {"POST", "PUT", "PATCH"} and not length:
        # sense Content-Length (chunked): llegim amb límit
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > limit:
                return JSONResponse({"detail": "Petició massa gran"}, status_code=413)
        sent = False

        async def receive():
            nonlocal sent
            if sent:
                return {"type": "http.disconnect"}
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        request = Request(request.scope, receive)
    return await call_next(request)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    if not request.url.path.startswith(("/docs", "/redoc")):
        resp.headers.setdefault("Content-Security-Policy",
                                "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                                "frame-ancestors 'none'")
    return resp


_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(request: Request) -> None:
    ip = request.client.host if request.client else "?"
    now = time.monotonic()
    q = _hits[ip]
    while q and now - q[0] > 60:
        q.popleft()
    if len(_hits) > 5000:  # evita creixement il·limitat
        for k in [k for k, v in _hits.items() if not v or now - v[-1] > 60]:
            del _hits[k]
    if len(q) >= settings.rate_limit_per_min:
        raise HTTPException(429, "Massa peticions, espera un moment")
    q.append(now)


api = APIRouter(prefix="/api")


# ---------------------------------------------------------------------- helpers
class PrintOpts:
    def __init__(self, wait: bool = Query(True, description="Espera que s'acabi d'imprimir abans de respondre"),
                 timeout: float = Query(30.0, ge=1, le=120, description="Segons màxims d'espera"),
                 callback_url: str | None = Query(None, description="URL a la qual notificar el resultat (POST, signat HMAC)")):
        if not valid_callback(callback_url):
            raise HTTPException(422, "callback_url no vàlida (ha de ser http/https)")
        self.wait, self.timeout, self.callback_url = wait, timeout, callback_url


async def _dispatch(kind: str, title: str, data: bytes, o: PrintOpts, who: Principal) -> JSONResponse:
    try:
        job = await jobs.submit(kind, title, data, key_name=who.name, callback_url=o.callback_url)
    except PrinterError as exc:
        raise HTTPException(503, str(exc)) from exc
    if not o.wait:
        return JSONResponse(job.public(), status_code=202)
    try:
        await asyncio.wait_for(job.done.wait(), o.timeout)
    except TimeoutError:
        return JSONResponse(job.public(), status_code=202)
    if job.status == "error":
        raise HTTPException(502, f"Error d'impressió: {job.error}")
    return JSONResponse(job.public())


def _render(blocks, *, final_cut=False, copies=1) -> bytes:
    try:
        data = render.render_blocks(blocks, settings, final_cut=final_cut)
    except (render.RenderError, templating.TemplateError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return data * copies


async def _render_async(blocks, **kw) -> bytes:
    """Per a contingut pesat (imatges): fora de l'event loop."""
    return await asyncio.to_thread(_render, blocks, **kw)


async def _rich(fn, *args):
    try:
        return await asyncio.to_thread(fn, *args)
    except (render.RenderError, templating.TemplateError) as exc:
        raise HTTPException(422, str(exc)) from exc


# ------------------------------------------------------------------- impressió
printing = APIRouter(dependencies=[Depends(rate_limit)])


@printing.post("/print/text", summary="Imprimeix text amb estil")
async def print_text(req: TextRequest, o: PrintOpts = Depends(), who: Principal = Depends(PRINT)):
    block = TextBlock(**req.model_dump(include={"text", "align", "font", "bold", "underline",
                                                 "width", "height", "invert"}))
    data = _render([block], final_cut=req.cut, copies=req.copies)
    first = req.text.strip().splitlines()[0][:60] if req.text.strip() else "text"
    return await _dispatch("text", first, data, o, who)


@printing.post("/print/receipt", summary="Imprimeix un tiquet fet de blocs")
async def print_receipt(req: ReceiptRequest, o: PrintOpts = Depends(), who: Principal = Depends(PRINT)):
    data = await _render_async(req.blocks, final_cut=req.cut, copies=req.copies)
    return await _dispatch("receipt", req.title or render.summarize(req.blocks), data, o, who)


@printing.post("/print/image", summary="Imprimeix una imatge (base64 o data URL)")
async def print_image(req: ImageRequest, o: PrintOpts = Depends(), who: Principal = Depends(PRINT)):
    block = ImageBlock(**req.model_dump(exclude={"cut"}))
    data = await _render_async([block, FeedBlock(lines=1)], final_cut=req.cut)
    return await _dispatch("image", "imatge", data, o, who)


@printing.post("/print/raw", summary="Envia bytes ESC/POS en base64")
async def print_raw(req: RawRequest, o: PrintOpts = Depends(), who: Principal = Depends(PRINT)):
    try:
        data = base64.b64decode(req.data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(422, "base64 no vàlid") from exc
    return await _dispatch("raw", f"raw {len(data)} B", data, o, who)


@printing.post("/print/markdown", summary="Imprimeix Markdown (títols, llistes, taules, codi…)")
async def print_markdown(req: MarkdownRequest, o: PrintOpts = Depends(), who: Principal = Depends(PRINT)):
    blocks = await _rich(richtext.markdown_to_blocks, req.markdown, settings)
    data = await _render_async(blocks, final_cut=req.cut, copies=req.copies)
    first = req.markdown.strip().splitlines()[0].lstrip("# ").strip()[:60]
    return await _dispatch("markdown", first or "markdown", data, o, who)


@printing.post("/print/html", summary="Imprimeix HTML+CSS (renderitzat a 576 px d'ample)")
async def print_html(req: HtmlRequest, o: PrintOpts = Depends(), who: Principal = Depends(PRINT)):
    img = await _rich(richtext.html_to_image, req.html, settings)
    blocks = richtext.raster_blocks([img], req.dither, req.threshold)
    data = await _render_async(blocks, final_cut=req.cut, copies=req.copies)
    return await _dispatch("html", "html", data, o, who)


@printing.post("/print/pdf", summary="Imprimeix un PDF (multipart: file, pages, dither, cut)")
async def print_pdf(file: UploadFile = File(...), pages: str | None = Form(None),
                    dither: str = Form("threshold"), threshold: int = Form(160),
                    cut: bool = Form(True), copies: int = Form(1),
                    o: PrintOpts = Depends(), who: Principal = Depends(PRINT)):
    if dither not in {"floyd", "threshold"} or not 1 <= copies <= 10 or not 1 <= threshold <= 254:
        raise HTTPException(422, "Paràmetres no vàlids")
    raw = await file.read()
    imgs = await _rich(richtext.pdf_to_images, raw, pages, settings)
    blocks = richtext.raster_blocks(imgs, dither, threshold)
    data = await _render_async(blocks, final_cut=cut, copies=copies)
    return await _dispatch("pdf", file.filename or "pdf", data, o, who)


@printing.post("/print/test", summary="Pàgina de prova")
async def print_test(o: PrintOpts = Depends(), who: Principal = Depends(PRINT)):
    blocks = [
        TextBlock(text="THERMAL PRINT SERVICE", align="center", bold=True, width=2, height=2),
        TextBlock(text=f"v{VERSION} · mode {settings.mode}", align="center"),
        LineBlock(char="="),
        TextBlock(text="Normal  "), TextBlock(text="Negreta", bold=True),
        TextBlock(text="Subratllat", underline=1), TextBlock(text=" Invertit ", invert=True),
        TextBlock(text="Font B (petita)", font="b"),
        TextBlock(text="Doble amplada", width=2), TextBlock(text="Doble alçada", height=2),
        LineBlock(),
        TextBlock(text="Accents: àèéíòóúüçñ ÀÈÉÍÒÓÚÜÇÑ · l·l ¿¡ €"),
        ColumnsBlock(left="Cafè amb llet", right="1,50 €", fill="."),
        ColumnsBlock(left="Croissant", right="1,20 €", fill="."),
        ColumnsBlock(left="TOTAL", right="2,70 €", bold=True),
        LineBlock(),
        QRBlock(data="https://example.com", size=6),
        BarcodeBlock(data="123456789012", kind="CODE128", height=60),
        FeedBlock(lines=1),
        TextBlock(text="Si veus això bé, tot funciona.", align="center"),
    ]
    return await _dispatch("test", "pàgina de prova", _render(blocks, final_cut=True), o, who)


@printing.post("/cut", summary="Talla el paper")
async def cut(req: CutRequest | None = None, o: PrintOpts = Depends(), who: Principal = Depends(PRINT)):
    req = req or CutRequest()
    return await _dispatch("cut", "tall", _render([CutBlock(mode=req.mode, feed=req.feed)]), o, who)


@printing.post("/feed", summary="Avança paper")
async def feed(req: FeedRequest | None = None, o: PrintOpts = Depends(), who: Principal = Depends(PRINT)):
    req = req or FeedRequest()
    return await _dispatch("feed", f"avança {req.lines}", _render([FeedBlock(lines=req.lines)]), o, who)


@printing.post("/drawer", summary="Obre el calaix portamonedes")
async def drawer(req: DrawerRequest | None = None, o: PrintOpts = Depends(), who: Principal = Depends(PRINT)):
    req = req or DrawerRequest()
    return await _dispatch("drawer", "calaix", _render([DrawerBlock(pin=req.pin)]), o, who)


@printing.post("/jobs/{job_id}/reprint", summary="Reimprimeix un treball de l'historial")
async def reprint(job_id: str, o: PrintOpts = Depends(), who: Principal = Depends(PRINT)):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Treball no trobat")
    data = jobs.job_bytes(job_id)
    if data is None:
        raise HTTPException(409, "Aquest treball no es pot reimprimir")
    return await _dispatch(job.kind, job.title, data, o, who)


# ------------------------------------------------------------------- plantilles
@api.get("/templates", summary="Llista de plantilles", dependencies=[Depends(READ)])
async def tpl_list():
    return db.tpl_list()


@api.get("/templates/{tid}", summary="Una plantilla (per id o nom)", dependencies=[Depends(READ)])
async def tpl_get(tid: str):
    t = db.tpl_get(tid)
    if not t:
        raise HTTPException(404, "Plantilla no trobada")
    return t


def _tpl_check(body: TemplateIn) -> None:
    try:
        templating.validate_structure(body.blocks)
    except templating.TemplateError as exc:
        raise HTTPException(422, str(exc)) from exc


@api.post("/templates", status_code=201, summary="Crea una plantilla", dependencies=[Depends(ADMIN)])
async def tpl_create(body: TemplateIn):
    _tpl_check(body)
    if db.tpl_get(body.name):
        raise HTTPException(409, "Ja existeix una plantilla amb aquest nom")
    tid = uuid.uuid4().hex[:8]
    db.tpl_save(tid, body.name, body.blocks, body.sample, create=True)
    return db.tpl_get(tid)


@api.put("/templates/{tid}", summary="Actualitza una plantilla", dependencies=[Depends(ADMIN)])
async def tpl_update(tid: str, body: TemplateIn):
    cur = db.tpl_get(tid)
    if not cur:
        raise HTTPException(404, "Plantilla no trobada")
    _tpl_check(body)
    other = db.tpl_get(body.name)
    if other and other["id"] != cur["id"]:
        raise HTTPException(409, "Ja existeix una plantilla amb aquest nom")
    db.tpl_save(cur["id"], body.name, body.blocks, body.sample, create=False)
    return db.tpl_get(cur["id"])


@api.delete("/templates/{tid}", status_code=204, summary="Esborra una plantilla", dependencies=[Depends(ADMIN)])
async def tpl_delete(tid: str):
    cur = db.tpl_get(tid)
    if not cur or not db.tpl_delete(cur["id"]):
        raise HTTPException(404, "Plantilla no trobada")
    return Response(status_code=204)


@api.post("/templates/{tid}/preview", summary="Blocs resolts amb unes dades (sense imprimir)",
          dependencies=[Depends(READ)])
async def tpl_preview(tid: str, body: TemplatePreview):
    blocks = body.blocks
    if blocks is None:
        cur = db.tpl_get(tid)
        if not cur:
            raise HTTPException(404, "Plantilla no trobada")
        blocks = cur["blocks"]
    resolved = await _rich(templating.resolve, blocks, body.data)
    return {"blocks": [b.model_dump() for b in resolved]}


@printing.post("/templates/{tid}/print", summary="Imprimeix una plantilla amb dades")
async def tpl_print(tid: str, body: TemplatePrint, o: PrintOpts = Depends(), who: Principal = Depends(PRINT)):
    cur = db.tpl_get(tid)
    if not cur:
        raise HTTPException(404, "Plantilla no trobada")
    blocks = await _rich(templating.resolve, cur["blocks"], body.data)
    data = await _render_async(blocks, final_cut=body.cut, copies=body.copies)
    return await _dispatch("template", cur["name"], data, o, who)


# --------------------------------------------------------------- claus d'accés
@api.get("/keys", summary="Claus API", dependencies=[Depends(ADMIN)])
async def keys_list():
    return db.key_list()


@api.post("/keys", status_code=201, summary="Crea una clau (es mostra només una vegada)",
          dependencies=[Depends(ADMIN)])
async def keys_create(body: KeyIn):
    kid, raw = auth.create_key(body.name, sorted(set(body.perms)))
    return {"id": kid, "name": body.name, "perms": sorted(set(body.perms)), "key": raw}


@api.delete("/keys/{kid}", status_code=204, summary="Revoca una clau", dependencies=[Depends(ADMIN)])
async def keys_delete(kid: str):
    if not db.key_delete(kid):
        raise HTTPException(404, "Clau no trobada")
    return Response(status_code=204)


# ------------------------------------------------------------- estat i events
@app.get("/health", include_in_schema=False)
@app.get("/api/health", summary="Healthcheck (sense autenticació)")
async def health():
    return {"ok": True, "version": VERSION}


@api.get("/me", summary="Qui sóc (nom i permisos de la clau)")
async def me(who: Principal = Depends(ANY)):
    return {"name": who.name, "perms": sorted(who.perms)}


@api.get("/status", summary="Estat de la impressora i configuració", dependencies=[Depends(READ)])
async def status():
    info = await asyncio.to_thread(link.probe)
    return {
        "version": VERSION, "printer": info, "queue": jobs.snapshot()["queue"],
        "uptime": int(time.time() - jobs.started),
        "stats": jobs.stats,
        "config": {"mode": settings.mode, "cols": settings.cols, "cols_b": settings.cols_b,
                   "dots": settings.dots, "codepage": settings.codepage,
                   "feed_before_cut": settings.feed_before_cut, "auth": bool(settings.api_key),
                   "max_print_height_mm": settings.max_print_height_mm},
    }


@api.get("/jobs", summary="Historial de treballs", dependencies=[Depends(READ)])
async def list_jobs():
    return [j.public() for j in jobs.recent(100)]


@api.post("/events/ticket", summary="Tiquet d'un sol ús (60 s) per obrir el stream SSE")
async def events_ticket(who: Principal = Depends(READ)):
    return {"ticket": auth.issue_ticket(who), "expires_in": TICKET_TTL}


@api.get("/events", summary="Stream SSE amb l'estat en viu (cal ?ticket=)")
async def events(request: Request, ticket: str | None = Query(None)):
    who = auth.consume_ticket(ticket)
    if who is None or not who.can("read"):
        raise HTTPException(401, "Tiquet invàlid o caducat")
    q = jobs.subscribe()

    async def gen():
        try:
            yield f"data: {json.dumps(jobs.snapshot())}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    snap = await asyncio.wait_for(q.get(), 15)
                    yield f"data: {json.dumps(snap)}\n\n"
                except TimeoutError:
                    yield ": ping\n\n"
        finally:
            jobs.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/metrics", summary="Mètriques Prometheus", dependencies=[Depends(READ)], include_in_schema=False)
async def metrics():
    hw = (jobs._last_probe or {}).get("hw") or {}
    counts = db.job_counts()
    lines = [
        "# TYPE printer_connected gauge",
        f"printer_connected {int(bool((jobs._last_probe or {}).get('connected')))}",
        "# TYPE printer_paper_out gauge",
        f"printer_paper_out {int(hw.get('paper') == 'out')}",
        "# TYPE printer_queue_length gauge",
        f"printer_queue_length {jobs.snapshot()['queue']}",
        "# TYPE printer_jobs gauge",
        *[f'printer_jobs{{status="{k}"}} {v}' for k, v in sorted(counts.items())],
        "# TYPE printer_jobs_printed_total counter",
        f"printer_jobs_printed_total {jobs.stats['printed']}",
        "# TYPE printer_jobs_errors_total counter",
        f"printer_jobs_errors_total {jobs.stats['errors']}",
        "# TYPE printer_bytes_total counter",
        f"printer_bytes_total {jobs.stats['bytes']}",
        "# TYPE printer_uptime_seconds counter",
        f"printer_uptime_seconds {int(time.time() - jobs.started)}",
    ]
    return PlainTextResponse("\n".join(lines) + "\n")


# ----------------------------------------------------- previsualitzacions (PNG)
def _png(img) -> Response:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})


@api.get("/preview/qr", summary="PNG d'un QR (per a la vista prèvia)", dependencies=[Depends(READ)])
async def preview_qr(data: str = Query(..., min_length=1, max_length=2000),
                     size: int = Query(6, ge=1, le=16), ec: str = Query("M", pattern="^[LMQH]$")):
    try:
        return _png(render.make_qr_image(data, size, ec, settings))
    except render.RenderError as exc:
        raise HTTPException(422, str(exc)) from exc


_BARCODE_LIB = {"CODE128": "code128", "CODE39": "code39", "EAN13": "ean13", "EAN8": "ean8",
                "UPC-A": "upca", "ITF": "itf", "NW7": "codabar"}


@api.get("/preview/barcode", summary="PNG d'un codi de barres (vista prèvia)", dependencies=[Depends(READ)])
async def preview_barcode(data: str = Query(..., min_length=1, max_length=200),
                          kind: str = Query("CODE128"), height: int = Query(80, ge=1, le=255),
                          width: int = Query(3, ge=2, le=6),
                          text_pos: str = Query("BELOW", pattern="^(BELOW|ABOVE|BOTH|OFF)$")):
    import barcode
    from barcode.writer import ImageWriter

    name = _BARCODE_LIB.get(kind)
    if not name:
        raise HTTPException(422, f"Sense vista prèvia per a {kind}")
    try:
        code = barcode.get(name, data, writer=ImageWriter())
        mm = 25.4 / 203
        img = code.render({"module_width": width * mm, "module_height": height * mm,
                           "quiet_zone": 2, "write_text": text_pos != "OFF", "font_size": 8,
                           "text_distance": 2, "dpi": 203})
    except Exception as exc:
        raise HTTPException(422, f"Codi no vàlid per {kind}: {exc}") from exc
    return _png(img)


@api.post("/preview/markdown", summary="Markdown → blocs (per a la vista prèvia)", dependencies=[Depends(READ)])
async def preview_markdown(req: MarkdownRequest):
    blocks = await _rich(richtext.markdown_to_blocks, req.markdown, settings)
    return {"blocks": [b.model_dump() for b in blocks]}


def _canvas_png(imgs, dither, threshold) -> Response:
    out = []
    for im in imgs:
        out.append(render.to_canvas(im, settings, dither=dither, threshold=threshold))
    h = sum(c.height for c in out)
    from PIL import Image
    sheet = Image.new("1", (settings.dots, h), 1)
    y = 0
    for c in out:
        sheet.paste(c, (0, y))
        y += c.height
    return _png(sheet)


@api.post("/preview/html", summary="HTML → PNG tal com s'imprimirà", dependencies=[Depends(READ)])
async def preview_html(req: HtmlRequest):
    img = await _rich(richtext.html_to_image, req.html, settings)
    return _canvas_png([img], req.dither, req.threshold)


@api.post("/preview/pdf", summary="PDF → PNG tal com s'imprimirà", dependencies=[Depends(READ)])
async def preview_pdf(file: UploadFile = File(...), pages: str | None = Form(None),
                      dither: str = Form("threshold"), threshold: int = Form(160)):
    if dither not in {"floyd", "threshold"} or not 1 <= threshold <= 254:
        raise HTTPException(422, "Paràmetres no vàlids")
    imgs = await _rich(richtext.pdf_to_images, await file.read(), pages, settings)
    return _canvas_png(imgs, dither, threshold)


app.include_router(printing, prefix="/api")
app.include_router(api)
app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
