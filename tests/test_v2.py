import asyncio
import hashlib
import hmac
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import richtext, templating
from app.config import load_settings
from app.db import DB
from app.main import app, link, settings
from app.printer import JobManager, PrinterLink

H = {"X-API-Key": "secret"}


@pytest.fixture()
def client():
    with TestClient(app) as c:
        link.dummy_log.clear()
        yield c


# ------------------------------------------------------------------ claus
def test_keys_and_permissions(client):
    r = client.post("/api/keys", headers=H, json={"name": "caixa", "perms": ["print"]})
    assert r.status_code == 201
    key = r.json()["key"]
    kid = r.json()["id"]
    P = {"X-API-Key": key}
    assert client.get("/api/me", headers=P).json() == {"name": "caixa", "perms": ["print"]}
    assert client.get("/api/keys", headers=P).status_code == 403          # no és admin
    assert client.post("/api/print/text", headers=P, json={"text": "ok"}).status_code == 200
    assert client.get("/api/jobs", headers=P).status_code == 403           # no té read
    assert client.get("/api/jobs", headers=H).json()[0]["key"] == "caixa"  # el job recorda la clau
    # clau de només lectura no pot imprimir
    ro = client.post("/api/keys", headers=H, json={"name": "ro", "perms": ["read"]}).json()
    assert client.post("/api/print/text", headers={"X-API-Key": ro["key"]}, json={"text": "x"}).status_code == 403
    # revocada → 401
    assert client.delete(f"/api/keys/{kid}", headers=H).status_code == 204
    assert client.get("/api/me", headers=P).status_code == 401
    assert "tp_" not in json.dumps(client.get("/api/keys", headers=H).json())  # mai es guarda en clar


# --------------------------------------------------------------- plantilles
TPL = [
    {"type": "text", "text": "Albarà {{ num }}", "align": "center", "bold": True},
    {"type": "repeat", "items": "linies", "as": "l", "blocks": [
        {"type": "columns", "left": "{{ l.nom }}", "right": "{{ l.preu | money }}", "fill": "."}]},
    {"type": "text", "text": "Descompte aplicat", "if": "descompte"},
    {"type": "qr", "data": "https://x.test/{{ num }}"},
]
DATA = {"num": "A-17", "linies": [{"nom": "Cafè", "preu": 1.5}, {"nom": "Pa", "preu": 1234.5}]}


def test_resolve_repeat_if_and_filters():
    blocks = templating.resolve(TPL, DATA)
    kinds = [b.type for b in blocks]
    assert kinds == ["text", "columns", "columns", "qr"]
    assert blocks[0].text == "Albarà A-17"
    assert blocks[2].right == "1.234,50 €"
    assert templating.resolve(TPL, DATA | {"descompte": True})[3].text == "Descompte aplicat"


def test_template_errors():
    with pytest.raises(templating.TemplateError, match="no definida"):
        templating.resolve([{"type": "text", "text": "{{ falta }}"}], {})
    for evil in ("{{ ''.__class__.__mro__ }}", "{{ 'a' * 100000 }}", "{{ 2 ** 99999 }}",
                 "{{ cycler.__init__.__globals__ }}"):
        with pytest.raises(templating.TemplateError):
            templating.resolve([{"type": "text", "text": evil}], {})
    with pytest.raises(templating.TemplateError):
        templating.resolve([{"type": "nope"}], {})


def test_template_crud_and_print(client):
    body = {"name": "albara-test", "blocks": TPL, "sample": DATA}
    r = client.post("/api/templates", headers=H, json=body)
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    assert client.post("/api/templates", headers=H, json=body).status_code == 409
    assert client.get("/api/templates/albara-test", headers=H).json()["sample"]["num"] == "A-17"
    pv = client.post(f"/api/templates/{tid}/preview", headers=H, json={"data": DATA}).json()
    assert len(pv["blocks"]) == 4
    r = client.post(f"/api/templates/{tid}/print", headers=H, json={"data": DATA})
    assert r.status_code == 200 and r.json()["kind"] == "template"
    assert b"Alb" in link.dummy_log[-1]
    assert client.post(f"/api/templates/{tid}/print", headers=H, json={"data": {}}).status_code == 422
    body["name"] = "albara-renamed"
    assert client.put(f"/api/templates/{tid}", headers=H, json=body).json()["name"] == "albara-renamed"
    assert client.delete(f"/api/templates/{tid}", headers=H).status_code == 204
    assert client.get(f"/api/templates/{tid}", headers=H).status_code == 404


def test_template_numeric_from_variable(client):
    tpl = [{"type": "text", "text": "gran", "width": "{{ n }}", "height": "{{ n }}"}]
    b = templating.resolve(tpl, {"n": 3})[0]
    assert (b.width, b.height) == (3, 3)


# ----------------------------------------------------------------- markdown
MD = """# Títol

Un paràgraf **important** amb [enllaç](https://example.com).

- primer
- segon amb un text bastant llarg que ha de partir-se en diverses línies perquè no hi cap en una sola
  1. niat

| Article | Preu |
|---|---:|
| Cafè | 1,50 € |
| Croissant amb xocolata | 12,00 € |

---
```
codi
```
"""


def test_markdown_blocks(client):
    blocks = richtext.markdown_to_blocks(MD, settings)
    types = [b.type for b in blocks]
    assert types[0] == "text" and blocks[0].width == 2 and blocks[0].bold
    assert "line" in types
    assert any(b.type == "text" and b.font == "b" for b in blocks)
    text = "\n".join(b.text for b in blocks if b.type == "text")
    assert "https://example.com" in text and "- primer" in text
    assert all(len(ln) <= settings.cols for b in blocks if b.type == "text" and b.font == "a" and b.width == 1 and not b.wrap
               for ln in b.text.split("\n"))
    r = client.post("/api/print/markdown", headers=H, json={"markdown": MD})
    assert r.status_code == 200 and r.json()["kind"] == "markdown"
    assert client.post("/api/print/markdown", headers=H, json={"markdown": "   "}).status_code == 422
    pv = client.post("/api/preview/markdown", headers=H, json={"markdown": MD}).json()
    assert len(pv["blocks"]) == len(blocks)


# ---------------------------------------------------------------------- pdf
def make_pdf(pages=2):
    imgs = [Image.new("RGB", (400, 300), "white") for _ in range(pages)]
    for i, im in enumerate(imgs):
        for x in range(40, 200):
            for y in range(40 + i * 10, 80 + i * 10):
                im.putpixel((x, y), (0, 0, 0))
    buf = io.BytesIO()
    imgs[0].save(buf, "PDF", save_all=True, append_images=imgs[1:])
    return buf.getvalue()


def test_pdf(client):
    pdf = make_pdf(3)
    files = {"file": ("doc.pdf", pdf, "application/pdf")}
    r = client.post("/api/print/pdf", headers=H, files=files, data={"pages": "1-2"})
    assert r.status_code == 200, r.text
    assert len(link.dummy_log[-1]) > 1000
    assert client.post("/api/print/pdf", headers=H, files={"file": ("x.pdf", b"no", "application/pdf")}).status_code == 422
    r = client.post("/api/preview/pdf", headers=H, files=files)
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    assert Image.open(io.BytesIO(r.content)).width == settings.dots


def test_pdf_too_long(client):
    s = load_settings()
    tall = Image.new("RGB", (400, 8000), "white")
    tall.putpixel((5, 7990), (0, 0, 0))
    buf = io.BytesIO()
    tall.save(buf, "PDF")
    with pytest.raises(Exception, match="massa llarg"):
        from dataclasses import replace
        richtext.pdf_to_images(buf.getvalue(), None, replace(s, max_print_height_mm=100))


def test_html_if_available(client):
    try:
        import weasyprint  # noqa: F401
    except (ImportError, OSError):  # sense pango (p.ex. Windows natiu)
        pytest.skip("WeasyPrint no disponible")
    r = client.post("/api/print/html", headers=H, json={"html": "<h1>Hola</h1><p>món</p>"})
    assert r.status_code == 200


# -------------------------------------------------------------- persistència
def test_pending_jobs_resume_after_restart(tmp_path):
    path = str(tmp_path / "p.db")
    s = load_settings()
    db1 = DB(path)
    db1.job_insert({"id": "abc12345", "kind": "text", "title": "pendent", "status": "queued",
                    "created": "2026-01-01T00:00:00+00:00", "size": 4, "key_name": "env"}, b"\x1b@hi")
    db1.job_insert({"id": "lost0000", "kind": "text", "title": "sense dades", "status": "printing",
                    "created": "2026-01-01T00:00:00+00:00", "size": 99}, None)
    lk = PrinterLink(s)

    async def run():
        jm = JobManager(lk, s, DB(path))   # "reinici": nova instància sobre el mateix fitxer
        await jm.start()
        await asyncio.sleep(0.4)
        await jm.stop()
        return jm

    jm = asyncio.run(run())
    assert lk.dummy_log == [b"\x1b@hi"]
    statuses = {j.id: j.status for j in jm.recent(10)}
    assert statuses == {"abc12345": "done", "lost0000": "error"}
    assert jm.job_bytes("abc12345") == b"\x1b@hi"  # es pot reimprimir


def test_history_survives_and_prunes():
    db = DB(":memory:")
    for i in range(10):
        db.job_insert({"id": f"j{i}", "kind": "t", "title": "x", "status": "done",
                       "created": "c", "size": 1}, b"x")
    db.jobs_prune(3)
    assert [r["id"] for r in db.jobs_recent(10)] == ["j9", "j8", "j7"]


# --------------------------------------------------------- estat, mètriques, callback
def test_hw_status_and_metrics(client):
    link.dummy_hw = {"paper": "out", "cover": False}
    try:
        for _ in range(40):  # el poller refresca cada 3 s; forcem un probe directe
            break
        snap = client.get("/api/status", headers=H).json()
        assert snap["printer"]["hw"] == {"paper": "out", "cover": False}
    finally:
        link.dummy_hw = None
    m = client.get("/metrics", headers=H)
    assert m.status_code == 200 and "printer_jobs_printed_total" in m.text
    assert client.get("/metrics").status_code == 401


def test_callback_is_signed(client):
    got = {}
    ev = threading.Event()

    class Hd(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            got.update(body=body, sig=self.headers["X-Signature"])
            self.send_response(204); self.end_headers(); ev.set()

        def log_message(self, *a): pass

    srv = HTTPServer(("127.0.0.1", 0), Hd)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_port}/hook"
        r = client.post("/api/print/text", headers=H, params={"callback_url": url}, json={"text": "cb"})
        assert r.status_code == 200
        assert ev.wait(5)
        expect = "sha256=" + hmac.new(settings.callback_secret.encode(), got["body"], hashlib.sha256).hexdigest()
        assert got["sig"] == expect
        assert json.loads(got["body"])["status"] == "done"
    finally:
        srv.shutdown()
    assert client.post("/api/print/text", headers=H, params={"callback_url": "ftp://x"},
                       json={"text": "x"}).status_code == 422


# ------------------------------------------------------------ tiquets SSE
def _open_sse(client, ticket):
    with client.stream("GET", f"/api/events?ticket={ticket}") as r:
        return r.status_code


def test_events_ticket_flow(client):
    from app.main import auth
    assert client.post("/api/events/ticket").status_code == 401
    r = client.post("/api/events/ticket", headers=H)
    assert r.status_code == 200 and r.json()["expires_in"] == 60
    t = r.json()["ticket"]
    assert _open_sse(client, t) == 200
    assert _open_sse(client, t) == 401            # un sol ús

    t2 = client.post("/api/events/ticket", headers=H).json()["ticket"]
    who, _ = auth._tickets[t2]
    auth._tickets[t2] = (who, 0.0)                # caducat
    assert _open_sse(client, t2) == 401


def test_events_ticket_needs_read(client):
    key = client.post("/api/keys", headers=H, json={"name": "nomes-print", "perms": ["print"]}).json()["key"]
    assert client.post("/api/events/ticket", headers={"X-API-Key": key}).status_code == 403


def test_key_in_url_rejected(client):
    assert client.get("/api/events?key=secret").status_code == 401
    assert client.get("/api/jobs?key=secret").status_code == 401


def test_access_log_redaction():
    import logging

    from app.main import _RedactAccess
    rec = logging.LogRecord("uvicorn.access", 20, "", 0, '%s - "%s %s HTTP/%s" %d',
                            ("1.2.3.4:5", "GET", "/api/events?ticket=abc&x=1", "1.1", 200), None)
    _RedactAccess().filter(rec)
    assert "abc" not in rec.getMessage() and "ticket=***" in rec.getMessage()
