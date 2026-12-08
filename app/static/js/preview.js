// Renderitza els blocs com un tiquet de paper, el més fidel possible a l'impressió real.
import { api } from './api.js';

export const cfg = { cols: 48, cols_b: 64, dots: 576 };

/* ── mateix algorisme que app/render.py::wrap_line ── */
export function wrapLine(line, cols) {
  if (line.length <= cols) return [line];
  const out = [];
  let cur = '';
  for (let word of line.split(' ')) {
    while (word.length > cols) {
      if (cur) { out.push(cur); cur = ''; }
      out.push(word.slice(0, cols));
      word = word.slice(cols);
    }
    if (!cur) cur = word;
    else if (cur.length + 1 + word.length <= cols) cur += ' ' + word;
    else { out.push(cur); cur = word; }
  }
  out.push(cur);
  return out;
}
const wrapText = (t, cols) => String(t).replace(/\r\n?/g, '\n').split('\n').flatMap((l) => wrapLine(l, cols));
const colsFor = (font, w) => Math.max(Math.floor((font === 'b' ? cfg.cols_b : cfg.cols) / (w || 1)), 1);

export function columnsLine(left, right, fill, cols) {
  const room = cols - right.length - 1;
  if (left.length > room) left = left.slice(0, Math.max(room, 0));
  return left + fill.repeat(Math.max(cols - left.length - right.length, 0)) + right;
}

/* ── dithering de la vista prèvia (Floyd–Steinberg o llindar) ── */
const ditherCache = new Map();
export function ditherCanvas(img, b) {
  const key = [img.src.length, img.src.slice(-40), b.width_pct, b.dither, b.threshold, b.invert].join('|');
  if (ditherCache.has(key)) return ditherCache.get(key);
  const w = Math.max(8, Math.floor((cfg.dots * b.width_pct) / 100));
  const h = Math.max(1, Math.round((img.naturalHeight * w) / img.naturalWidth));
  const c = document.createElement('canvas');
  c.width = w; c.height = h;
  const ctx = c.getContext('2d');
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, w, h);
  ctx.drawImage(img, 0, 0, w, h);
  const px = ctx.getImageData(0, 0, w, h);
  const g = new Float32Array(w * h);
  for (let i = 0; i < g.length; i++) {
    const o = i * 4;
    g[i] = 0.299 * px.data[o] + 0.587 * px.data[o + 1] + 0.114 * px.data[o + 2];
    if (b.invert) g[i] = 255 - g[i];
  }
  const t = b.dither === 'threshold' ? b.threshold : 128;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = y * w + x;
      const old = g[i];
      const nv = old > t ? 255 : 0;
      const err = old - nv;
      g[i] = nv;
      if (b.dither !== 'threshold') {
        if (x + 1 < w) g[i + 1] += (err * 7) / 16;
        if (y + 1 < h) {
          if (x > 0) g[i + w - 1] += (err * 3) / 16;
          g[i + w] += (err * 5) / 16;
          if (x + 1 < w) g[i + w + 1] += err / 16;
        }
      }
    }
  }
  for (let i = 0; i < g.length; i++) {
    const v = g[i] > 127 ? 255 : 0, o = i * 4;
    px.data[o] = px.data[o + 1] = px.data[o + 2] = v;
    px.data[o + 3] = 255;
  }
  ctx.putImageData(px, 0, 0);
  if (ditherCache.size > 12) ditherCache.delete(ditherCache.keys().next().value);
  ditherCache.set(key, c);
  return c;
}

const imgCache = new Map();
function loadImage(src) {
  if (!imgCache.has(src)) {
    const im = new Image();
    im.src = src;
    imgCache.set(src, im);
  }
  return imgCache.get(src);
}

/* ── PNG de QR/barcode via API (amb cache) ── */
const blobCache = new Map();
async function previewUrl(path) {
  if (!blobCache.has(path)) {
    blobCache.set(path, api(path, { blob: true }).then((b) => URL.createObjectURL(b)));
    if (blobCache.size > 40) blobCache.delete(blobCache.keys().next().value);
  }
  return blobCache.get(path);
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function textLine(str, b, extra = '') {
  const d = el('div', 'ln' + extra, str === '' ? ' ' : str);
  d.style.setProperty('--w', b.width || 1);
  d.style.setProperty('--h', b.height || 1);
  d.style.setProperty('--al', b.align || 'left');
  if (b.font === 'b') d.style.setProperty('--f', cfg.cols / cfg.cols_b);
  if (b.bold) d.classList.add('b');
  if (b.underline === 1) d.classList.add('u');
  if (b.underline === 2) d.classList.add('u2');
  if (b.invert) d.classList.add('inv');
  return d;
}

function imageBox(align) {
  const box = el('div', 'p-img');
  box.style.justifyContent = { left: 'flex-start', center: 'center', right: 'flex-end' }[align || 'center'];
  return box;
}

function qrParams(b) {
  return `/api/preview/qr?data=${encodeURIComponent(b.data || '')}&size=${b.size || 6}&ec=${b.ec || 'M'}`;
}
function barParams(b) {
  const q = new URLSearchParams({ data: b.data || '', kind: b.kind, height: b.height, width: b.width, text_pos: b.text_pos });
  return `/api/preview/barcode?${q}`;
}

function remoteImage(box, path, fallback) {
  const img = new Image();
  previewUrl(path).then((url) => {
    img.onload = () => { img.style.width = `${Math.min(100, (img.naturalWidth / cfg.dots) * 100)}%`; };
    img.src = url;
  }).catch(() => { box.textContent = fallback; box.classList.add('p-note'); });
  box.appendChild(img);
}

export function renderPaper(root, blocks) {
  root.replaceChildren();
  const inner = el('div', 'paper-inner');
  root.appendChild(inner);
  if (!blocks.length) { inner.appendChild(el('div', 'p-empty', 'El tiquet és buit')); return; }

  for (const b of blocks) {
    switch (b.type) {
      case 'text': {
        const lines = b.wrap === false ? String(b.text).split('\n') : wrapText(b.text, colsFor(b.font, b.width));
        lines.forEach((l) => inner.appendChild(textLine(l, b)));
        break;
      }
      case 'columns': {
        const cols = colsFor(b.font, b.width);
        inner.appendChild(textLine(columnsLine(b.left || '', b.right || '', b.fill || ' ', cols), b));
        break;
      }
      case 'line':
        inner.appendChild(textLine((b.char || '-').repeat(colsFor(b.font, 1)), { font: b.font }));
        break;
      case 'feed': {
        const sp = el('span', 'p-sp');
        sp.style.height = `${(b.lines || 1) * 1.28}em`;
        inner.appendChild(sp);
        break;
      }
      case 'cut':
        inner.appendChild(el('div', 'p-cut', '✂ tall'));
        break;
      case 'repeat':
        inner.appendChild(el('div', 'p-note', `↻ repeat ${b.items || ''}`));
        break;
      case 'drawer':
        inner.appendChild(el('div', 'p-note', `⎍ obre calaix (pin ${b.pin || 2})`));
        break;
      case 'qr': {
        const box = imageBox(b.align);
        if (b.data) remoteImage(box, qrParams(b), '[QR]');
        inner.appendChild(box);
        break;
      }
      case 'barcode': {
        const box = imageBox(b.align);
        if (b.data) remoteImage(box, barParams(b), `[${b.kind}: ${b.data}]`);
        inner.appendChild(box);
        break;
      }
      case 'image': {
        const box = imageBox(b.align);
        if (b.data) {
          const im = loadImage(b.data);
          const draw = () => {
            const c = ditherCanvas(im, b);
            c.style.width = `${(c.width / cfg.dots) * 100}%`;
            box.replaceChildren(c);
          };
          if (im.complete && im.naturalWidth) draw(); else im.addEventListener('load', draw, { once: true });
        } else box.appendChild(el('div', 'p-note', '[sense imatge]'));
        inner.appendChild(box);
        break;
      }
    }
  }
}

/* Redimensiona una imatge del disc a ≤ 900 px i la torna com a data URL PNG (sense transparència). */
export function fileToDataUrl(file, maxW = 900) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const im = new Image();
    im.onload = () => {
      const s = Math.min(1, maxW / im.naturalWidth);
      const c = document.createElement('canvas');
      c.width = Math.max(1, Math.round(im.naturalWidth * s));
      c.height = Math.max(1, Math.round(im.naturalHeight * s));
      const ctx = c.getContext('2d');
      ctx.fillStyle = '#fff';
      ctx.fillRect(0, 0, c.width, c.height);
      ctx.drawImage(im, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url);
      resolve(c.toDataURL('image/png'));
    };
    im.onerror = () => { URL.revokeObjectURL(url); reject(new Error('No es pot llegir la imatge')); };
    im.src = url;
  });
}

/* Missatge d'error/estat dins el paper */
export function renderMessage(root, text, isError = false) {
  root.replaceChildren();
  const inner = el('div', 'paper-inner');
  inner.appendChild(el('div', isError ? 'p-note p-err' : 'p-empty', text));
  root.appendChild(inner);
}

/* Mostra una imatge ja rasteritzada pel servidor (HTML/PDF) dins el paper */
export function renderPicture(root, url) {
  root.replaceChildren();
  const inner = el('div', 'paper-inner');
  const box = el('div', 'p-img');
  const im = new Image();
  im.src = url;
  box.appendChild(im);
  inner.appendChild(box);
  root.appendChild(inner);
}
