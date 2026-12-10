# Thermal Print Service

[English](README.md) · [Català](README.ca.md)

[![CI](https://github.com/Gerijacki/printer/actions/workflows/ci.yml/badge.svg)](https://github.com/Gerijacki/printer/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)

Self-hosted print server for **80 mm ESC/POS thermal receipt printers** (tested with Iggual TP7001 / TP Easy 80).
Print from any app with a simple HTTP API: text, receipts, images, Markdown, HTML, PDF, QR codes and barcodes,
reusable Jinja2 templates, a persistent job queue, live status (SSE) and a web dashboard.

## Features
- REST API (FastAPI) with OpenAPI docs at `/docs`
- Per-app API keys with `read` / `print` / `admin` permissions (stored hashed)
- Templates with data (sandboxed Jinja2), Markdown / HTML / PDF printing, QR and barcodes
- Persistent queue (SQLite), automatic resume after restart, reprint
- HMAC-signed webhooks (callbacks) with SSRF protection, live events via one-time SSE tickets
- Prometheus metrics (`/metrics`), rate limiting, security headers
- Docker (+ optional Caddy HTTPS), Windows via usbipd, no-printer `dummy` mode for development

## Quick start (Linux server)
```bash
cp .env.example .env        # set API_KEY (and VID/PID, see `lsusb`)
sudo cp 99-thermal-printer.rules /etc/udev/rules.d/ && sudo udevadm control --reload && sudo udevadm trigger
docker compose up -d --build
```
Dashboard: `http://server:8000` · Swagger: `/docs` · Metrics: `/metrics`.
HTTPS: `PUBLIC_HOST=print.example.com docker compose --profile caddy up -d`.
Data (history, templates, keys) lives in `./data` (SQLite).

### Windows + Docker Desktop
```powershell
.\scripts\attach-usb.ps1 -VidPid 0483:5743     # first time as administrator (usbipd-win)
docker compose -f docker-compose.yml -f docker-compose.windows.yml up -d --build
```

## Examples
```bash
curl -X POST $URL/api/print/text -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"text":"Hello!","align":"center","bold":true,"width":2,"height":2}'

curl -X POST $URL/api/print/markdown -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"markdown":"# Shopping\n- milk\n- bread\n"}'

curl -X POST $URL/api/print/pdf -H "X-API-Key: $KEY" -F file=@invoice.pdf -F pages=1-2
```
Every `print/*` endpoint accepts `?wait=false` (returns 202) and `?callback_url=https://...`
(POST with the result, signed with HMAC-SHA256 in `X-Signature`, secret `CALLBACK_SECRET`).
Callbacks to private/internal addresses are blocked by default (SSRF); allow them with
`CALLBACK_ALLOW_PRIVATE=1` or `CALLBACK_ALLOWED_HOSTS`.

## Security notes
- `API_KEY` is the master key: keep it in `.env` (git-ignored) and use limited keys for browsers and apps.
- Keys are only accepted via header (`X-API-Key` / `Bearer`), never in URLs. SSE uses one-time 60 s tickets.
- Set `CORS_ORIGINS` to your real origins in production. Put the service behind HTTPS.
- See [SECURITY.md](SECURITY.md) to report vulnerabilities.

## Development (no printer needed)
```bash
pip install -r requirements-dev.txt
PRINTER_MODE=dummy API_KEY=secret DB_PATH=:memory: uvicorn app.main:app --reload
pytest
```
HTML rendering (WeasyPrint) needs pango: it works inside Docker; those tests are skipped on native Windows.
Full usage guide (templates, keys, permissions): [README.ca.md](README.ca.md). Contributions welcome: [CONTRIBUTING.md](CONTRIBUTING.md).

## License
[MIT](LICENSE)
