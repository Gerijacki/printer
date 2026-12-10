# Thermal Print Service

[English](README.md) · **Català**

[![CI](https://github.com/Gerijacki/printer/actions/workflows/ci.yml/badge.svg)](https://github.com/Gerijacki/printer/actions/workflows/ci.yml) [![Llicència: MIT](https://img.shields.io/badge/llic%C3%A8ncia-MIT-green.svg)](LICENSE)

Plataforma d'impressió (FastAPI + python-escpos) per a impressores tèrmiques ESC/POS 80 mm
(Iggual TP7001 / TP Easy 80): API HTTP, plantilles amb dades, Markdown/HTML/PDF i dashboard web.

## Posada en marxa (servidor Linux)
```bash
cp .env.example .env        # edita API_KEY (i VID/PID; mira `lsusb`)
sudo cp 99-thermal-printer.rules /etc/udev/rules.d/ && sudo udevadm control --reload && sudo udevadm trigger
docker compose up -d --build
```
Dashboard: `http://servidor:8000` · Swagger: `/docs` · Mètriques: `/metrics`.
HTTPS: `PUBLIC_HOST=print.exemple.com docker compose --profile caddy up -d` (Caddy + Let's Encrypt).
Les dades (historial, plantilles, claus) es guarden a `./data` (SQLite).

### Windows + Docker Desktop
```powershell
.\scripts\attach-usb.ps1 -VidPid 0483:5743     # 1a vegada com a administrador (usbipd-win)
docker compose -f docker-compose.yml -f docker-compose.windows.yml up -d --build
```

## Claus i permisos
`API_KEY` (.env) és la clau mestra. Des del dashboard (Estat) crea claus per app amb permisos
`print` (imprimir), `read` (consultar) i `admin` (plantilles i claus). Capçalera `X-API-Key` o `Authorization: Bearer`.

La clau **només** s'accepta per capçalera (mai per URL: acabaria als logs i proxies). El stream en viu
(`/api/events`) s'obre amb un tiquet d'un sol ús de 60 s: `POST /api/events/ticket` (permís `read`) →
`GET /api/events?ticket=…`. `ALLOW_QUERY_KEY=1` reactiva `?key=` (deprecat, amb avís als logs).
L'access log d'uvicorn amaga `key=`/`ticket=`. Al navegador fes servir claus `read`+`print`, no la mestra.

## Exemples
```bash
# Text
curl -X POST $URL/api/print/text -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"text":"Hola!","align":"center","bold":true,"width":2,"height":2}'

# Markdown
curl -X POST $URL/api/print/markdown -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"markdown":"# Compra\n- llet\n- pa\n"}'

# PDF
curl -X POST $URL/api/print/pdf -H "X-API-Key: $KEY" -F file=@factura.pdf -F pages=1-2

# Plantilla amb dades (creada al dashboard o via POST /api/templates)
curl -X POST $URL/api/templates/albara/print -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"data":{"num":"A-1","linies":[{"q":2,"nom":"Cafè","preu":1.5}],"total":3}}'
```
Qualsevol `print/*` accepta `?wait=false` (respon 202 i continua) i `?callback_url=https://...`
(rep un POST amb el resultat, signat amb HMAC-SHA256 a `X-Signature`, secret `CALLBACK_SECRET`).
Per seguretat (SSRF) els callbacks a adreces internes/privades es bloquegen; permet-les amb `CALLBACK_ALLOW_PRIVATE=1` o `CALLBACK_ALLOWED_HOSTS`.

## Plantilles
Blocs: `text, columns, line, qr, barcode, image, feed, cut, drawer` i `repeat`. Els camps de text admeten Jinja2
(sandbox): `{{ nom }}`, filtres `money`, `date`, `pad`; `"if": "descompte"` per a blocs condicionals;
`{"type":"repeat","items":"linies","as":"l","blocks":[...]}` per a llistes.

## Desenvolupament (sense impressora)
```bash
pip install -r requirements-dev.txt
PRINTER_MODE=dummy API_KEY=secret DB_PATH=:memory: uvicorn app.main:app --reload
pytest
```
El renderitzat HTML (WeasyPrint) necessita pango: funciona dins Docker; a Windows natiu els seus tests se salten.

## Llicència i seguretat
MIT, vegeu [LICENSE](LICENSE). Per reportar vulnerabilitats, vegeu [SECURITY.md](SECURITY.md).
