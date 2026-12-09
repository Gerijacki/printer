import base64
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import app, link
from app import render
from app.config import load_settings

H = {"X-API-Key": "secret"}


@pytest.fixture()
def client():
    with TestClient(app) as c:
        link.dummy_log.clear()
        yield c


def last_bytes():
    return link.dummy_log[-1]


def test_health_is_public(client):
    assert client.get("/health").json()["ok"] is True


def test_auth_required(client):
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/status", headers={"X-API-Key": "nope"}).status_code == 401
    assert client.get("/api/status", headers=H).status_code == 200
    assert client.get("/api/status?key=secret").status_code == 401  # clau per URL ja no s'accepta


def test_print_text(client):
    r = client.post("/api/print/text", headers=H, json={"text": "Hola món €", "bold": True})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "done"
    data = last_bytes()
    assert data.startswith(b"\x1b@")
    assert b"Hola m" in data
    assert b"\x1dV" in data  # tall final


def test_receipt_all_blocks(client):
    png = io.BytesIO()
    Image.new("RGB", (100, 50), "gray").save(png, "PNG")
    body = {
        "blocks": [
            {"type": "text", "text": "TIQUET", "align": "center", "width": 2, "height": 2},
            {"type": "columns", "left": "Cafè", "right": "1,50", "fill": "."},
            {"type": "line"},
            {"type": "qr", "data": "https://example.com"},
            {"type": "barcode", "data": "12345678", "kind": "CODE128"},
            {"type": "image", "data": base64.b64encode(png.getvalue()).decode()},
            {"type": "feed", "lines": 2},
            {"type": "drawer"},
        ],
        "copies": 2,
    }
    r = client.post("/api/print/receipt", headers=H, json=body)
    assert r.status_code == 200, r.text
    assert len(last_bytes()) > 500
    assert last_bytes().count(b"\x1b@") == 2  # dues còpies


def test_invalid_block_422(client):
    r = client.post("/api/print/receipt", headers=H, json={"blocks": [{"type": "nope"}]})
    assert r.status_code == 422


def test_bad_barcode_422(client):
    r = client.post("/api/print/receipt", headers=H,
                    json={"blocks": [{"type": "barcode", "data": "abc", "kind": "EAN13"}]})
    assert r.status_code == 422


def test_bad_image_422(client):
    r = client.post("/api/print/image", headers=H, json={"data": "bm90IGFuIGltYWdl"})
    assert r.status_code == 422


def test_raw_and_history_and_reprint(client):
    raw = base64.b64encode(b"\x1b@hello\n").decode()
    r = client.post("/api/print/raw", headers=H, json={"data": raw})
    assert r.status_code == 200
    job_id = r.json()["id"]
    assert last_bytes() == b"\x1b@hello\n"
    assert client.get("/api/jobs", headers=H).json()[0]["id"] == job_id
    link.dummy_log.clear()
    assert client.post(f"/api/jobs/{job_id}/reprint", headers=H).status_code == 200
    assert last_bytes() == b"\x1b@hello\n"


def test_utility_endpoints(client):
    for path in ("/api/cut", "/api/feed", "/api/drawer", "/api/print/test"):
        assert client.post(path, headers=H).status_code == 200, path


def test_previews(client):
    r = client.get("/api/preview/qr?data=hola", headers=H)
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    r = client.get("/api/preview/barcode?data=12345&kind=CODE128", headers=H)
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"


def test_wrap_matches_expectations():
    assert render.wrap_line("hola", 10) == ["hola"]
    assert render.wrap_line("una frase bastant llarga", 10) == ["una frase", "bastant", "llarga"]
    assert render.wrap_line("x" * 25, 10) == ["x" * 10, "x" * 10, "x" * 5]
    assert render.columns_line("Cafè", "1,50", ".", 20) == "Cafè" + "." * 12 + "1,50"
    assert len(render.columns_line("a" * 40, "9,99", " ", 20)) == 20


def test_settings_parse(monkeypatch):
    monkeypatch.setenv("PRINTER_VID", "0x0416")
    monkeypatch.setenv("PRINTER_PID", "5011")
    s = load_settings()
    assert (s.vid, s.pid) == (0x0416, 0x5011)
