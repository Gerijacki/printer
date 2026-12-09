import { api, getKey, setKey } from './api.js';
import { cfg, renderPaper, renderMessage, renderPicture, fileToDataUrl } from './preview.js';
import { TYPES, renderFields, mountBuilder, BUILTIN_TEMPLATES, BUILTIN_SAMPLES, loadUserTemplates, saveUserTemplates } from './builder.js';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

/* ═════════ estat ═════════ */
const state = {
  tab: 'quick',
  quick: { text: $('#q-text').value, align: 'left', bold: false, underline: false, invert: false, fontb: false, w: 1, h: 1 },
  ticket: structuredClone(BUILTIN_TEMPLATES['Tiquet cafeteria']),
  image: TYPES.image.make(),
  codes: { kind: 'qr', qr: { ...TYPES.qr.make(), data: 'https://example.com' }, barcode: TYPES.barcode.make() },
  jobs: [],
  printing: false,
  me: { name: '', perms: [] },
  serverTpl: [],
  tplCurrent: null,          // {src:'server'|'local'|'builtin', name}
  resolved: null,            // {sig, blocks?, error?}
  doc: { mode: 'md', md: '# Títol\n\nEscriu **Markdown** aquí.\n\n- element\n- altre element\n\n| Article | Preu |\n|---|---:|\n| Cafè | 1,50 € |\n', html: '<div style="text-align:center;font-size:40px;font-weight:800">HOLA</div>\n<p style="font-size:24px">Això és <b>HTML</b> amb CSS.</p>', pdf: null, blocks: [], pictureUrl: null, error: null },
};

const PREVIEW_TABS = new Set(['quick', 'ticket', 'image', 'codes', 'doc']);
const isAdmin = () => state.me.perms.includes('admin');

function quickBlocks() {
  const q = state.quick;
  return [{
    type: 'text', text: q.text, align: q.align, font: q.fontb ? 'b' : 'a', bold: q.bold,
    underline: q.underline ? 1 : 0, width: q.w, height: q.h, invert: q.invert, wrap: true,
  }];
}

/* ¿El tiquet porta variables/condicions/repeticions? Llavors cal resoldre'l al servidor. */
const needsResolve = (blocks) => /\{\{|\{%|"type":"repeat"|"if":/.test(JSON.stringify(blocks));
const ticketData = () => { const raw = $('#tpl-data').value.trim(); return raw ? JSON.parse(raw) : {}; };

let resolveTimer = 0, resolveSeq = 0;
async function resolveTicket() {
  const seq = ++resolveSeq;
  let data;
  try { data = ticketData(); } catch (e) { return { error: `JSON de dades no vàlid: ${e.message}` }; }
  try {
    const r = await api('/api/templates/_/preview', { method: 'POST', body: { blocks: state.ticket, data } });
    return seq === resolveSeq ? { blocks: r.blocks } : null;
  } catch (e) { return seq === resolveSeq ? { error: e.message } : null; }
}
function scheduleResolve() {
  clearTimeout(resolveTimer);
  resolveTimer = setTimeout(async () => {
    const r = await resolveTicket();
    if (!r) return;
    state.resolved = r;
    refresh();
  }, 250);
}

function currentBlocks() {
  switch (state.tab) {
    case 'quick': return state.quick.text.trim() ? quickBlocks() : [];
    case 'ticket':
      if (!needsResolve(state.ticket)) return state.ticket;
      return state.resolved?.blocks || [];
    case 'doc': return state.doc.mode === 'md' ? state.doc.blocks : [];
    case 'image': return state.image.data ? [state.image] : [];
    case 'codes': {
      const b = state.codes[state.codes.kind];
      return b.data?.trim() ? [b] : [];
    }
    default: return [];
  }
}

/* ═════════ vista prèvia ═════════ */
const paper = $('#paper');
let raf = 0;
function refresh() {
  cancelAnimationFrame(raf);
  raf = requestAnimationFrame(() => {
    const show = PREVIEW_TABS.has(state.tab);
    $('.stage').style.visibility = show ? 'visible' : 'hidden';
    if (show) drawPaper();
    $('#print-btn').disabled = state.printing || !canPrint();
  });
}

function drawPaper() {
  if (state.tab === 'ticket' && needsResolve(state.ticket)) {
    if (!state.resolved) { renderMessage(paper, 'Resolent plantilla…'); scheduleResolve(); return; }
    if (state.resolved.error) { renderMessage(paper, state.resolved.error, true); return; }
  }
  if (state.tab === 'doc') {
    const d = state.doc;
    if (d.error) return renderMessage(paper, d.error, true);
    if (d.mode !== 'md') return d.pictureUrl ? renderPicture(paper, d.pictureUrl) : renderMessage(paper, d.mode === 'pdf' ? 'Tria un PDF' : 'Escriu HTML');
  }
  renderPaper(paper, currentBlocks());
}

function canPrint() {
  if (state.tab === 'ticket' && needsResolve(state.ticket)) return !!state.resolved?.blocks?.length;
  if (state.tab === 'doc') {
    const d = state.doc;
    if (d.error) return false;
    return d.mode === 'md' ? d.blocks.length > 0 : !!d.pictureUrl;
  }
  return currentBlocks().length > 0;
}

/* ═════════ pestanyes ═════════ */
function setTab(tab) {
  state.tab = tab;
  $$('#tabs button').forEach((b) => { const on = b.dataset.tab === tab; b.classList.toggle('on', on); b.setAttribute('aria-selected', on); });
  $$('.pane').forEach((p) => { p.hidden = p.dataset.pane !== tab; });
  $('#layout').style.gridTemplateColumns = PREVIEW_TABS.has(tab) || innerWidth <= 1000 ? '' : '1fr';
  if (tab === 'settings') { loadStatus(); loadKeys(); }
  if (tab === 'doc') updateDocPreview();
  if (tab === 'ticket') state.resolved = null;
  location.hash = tab;
  refresh();
}
$('#tabs').addEventListener('click', (e) => { const b = e.target.closest('button[data-tab]'); if (b) setTab(b.dataset.tab); });

/* ═════════ RÀPID ═════════ */
const qs = state.quick;
$('#q-text').addEventListener('input', (e) => { qs.text = e.target.value; refresh(); });
$('#q-align').addEventListener('click', (e) => {
  const b = e.target.closest('button'); if (!b) return;
  qs.align = b.dataset.v;
  $$('#q-align button').forEach((x) => x.classList.toggle('on', x === b));
  refresh();
});
for (const [id, key] of [['q-bold', 'bold'], ['q-underline', 'underline'], ['q-invert', 'invert'], ['q-fontb', 'fontb']]) {
  $(`#${id}`).addEventListener('change', (e) => { qs[key] = e.target.checked; refresh(); });
}
for (const [id, key] of [['q-w', 'w'], ['q-h', 'h']]) {
  $(`#${id}`).addEventListener('input', (e) => { qs[key] = Number(e.target.value); $(`#${id}-v`).textContent = `${e.target.value}×`; refresh(); });
}
$('#q-text').addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); doPrint(); } });

/* ═════════ TIQUET ═════════ */
const onTicketChange = () => { refresh(); if (needsResolve(state.ticket)) scheduleResolve(); updateCurl(); };
const builder = mountBuilder($('#blocks'), $('#palette'), state.ticket, onTicketChange);
$('#tpl-data').addEventListener('input', onTicketChange);
$('#tpl-data-box').addEventListener('toggle', updateCurl);
state.tplCurrent = { src: 'builtin', name: 'Tiquet cafeteria' };

function fillTemplates(selected) {
  const sel = $('#tpl-select');
  sel.replaceChildren();
  const group = (label, items) => {
    if (!items.length) return;
    const g = document.createElement('optgroup');
    g.label = label;
    items.forEach(([v, text]) => g.appendChild(new Option(text, v)));
    sel.appendChild(g);
  };
  group('Servidor (API)', state.serverTpl.map((x) => [`s:${x.name}`, x.name]));
  group('Exemples', Object.keys(BUILTIN_TEMPLATES).map((n) => [`b:${n}`, n]));
  group('Locals (aquest navegador)', Object.keys(loadUserTemplates()).map((n) => [`u:${n}`, n]));
  if (selected) sel.value = selected;
}
async function loadServerTemplates() {
  try { state.serverTpl = await api('/api/templates'); } catch { state.serverTpl = []; }
  fillTemplates($('#tpl-select').value);
}
const splitSel = () => { const v = $('#tpl-select').value; const i = v.indexOf(':'); return [v.slice(0, i), v.slice(i + 1)]; };
function setDataText(obj) { $('#tpl-data').value = JSON.stringify(obj ?? {}, null, 2); }

$('#tpl-load').addEventListener('click', () => {
  const [g, name] = splitSel();
  let src, sample = {};
  if (g === 's') { const x = state.serverTpl.find((y) => y.name === name); src = x?.blocks; sample = x?.sample; }
  else if (g === 'b') { src = BUILTIN_TEMPLATES[name]; sample = BUILTIN_SAMPLES[name]; }
  else { const x = loadUserTemplates()[name]; src = Array.isArray(x) ? x : x?.blocks; sample = x?.sample; }
  if (!src) return;
  state.ticket.splice(0, state.ticket.length, ...structuredClone(src));
  setDataText(sample);
  state.tplCurrent = { src: { s: 'server', b: 'builtin', u: 'local' }[g], name };
  state.resolved = null;
  if (needsResolve(state.ticket)) $('#tpl-data-box').open = true;
  builder.redraw(); updateCurl(); refresh();
});
$('#tpl-save').addEventListener('click', async () => {
  const cur = state.tplCurrent;
  const name = prompt('Nom de la plantilla:', cur?.src === 'builtin' ? '' : cur?.name || '');
  if (!name?.trim()) return;
  let sample = {};
  try { sample = ticketData(); } catch { return toast('El JSON de dades no és vàlid', 'err'); }
  const blocks = structuredClone(state.ticket);
  if (isAdmin()) {
    try {
      const exists = state.serverTpl.find((x) => x.name === name.trim());
      if (exists) await api(`/api/templates/${exists.id}`, { method: 'PUT', body: { name: name.trim(), blocks, sample } });
      else await api('/api/templates', { method: 'POST', body: { name: name.trim(), blocks, sample } });
      await loadServerTemplates();
      fillTemplates(`s:${name.trim()}`);
      state.tplCurrent = { src: 'server', name: name.trim() };
      updateCurl();
      toast(`Plantilla «${name.trim()}» desada al servidor`, 'ok');
    } catch (e) { toast(e.message, 'err'); }
    return;
  }
  const all = loadUserTemplates();
  all[name.trim()] = { blocks, sample };
  try { saveUserTemplates(all); } catch { return toast('No hi ha espai per desar (imatges massa grans?)', 'err'); }
  fillTemplates(`u:${name.trim()}`);
  toast(`Plantilla «${name.trim()}» desada en local (cal clau admin per desar-la al servidor)`, 'ok');
});
$('#tpl-del').addEventListener('click', async () => {
  const [g, name] = splitSel();
  if (g === 'b') return toast('Els exemples no es poden esborrar', 'err');
  if (!confirm(`Esborrar la plantilla «${name}»?`)) return;
  if (g === 's') {
    const x = state.serverTpl.find((y) => y.name === name);
    try { await api(`/api/templates/${x.id}`, { method: 'DELETE' }); await loadServerTemplates(); toast('Esborrada', 'ok'); } catch (e) { toast(e.message, 'err'); }
  } else { const all = loadUserTemplates(); delete all[name]; saveUserTemplates(all); fillTemplates(); }
});

function updateCurl() {
  const pre = $('#tpl-curl');
  const cur = state.tplCurrent;
  if (cur?.src !== 'server') { pre.hidden = true; return; }
  let data = '{}';
  try { data = JSON.stringify(ticketData()); } catch { /* deixa {} */ }
  pre.hidden = false;
  pre.textContent = `curl -X POST ${location.origin}/api/templates/${encodeURIComponent(cur.name)}/print \\\\\n  -H "X-API-Key: <la-teva-clau>" -H "Content-Type: application/json" \\\\\n  -d '{"data": ${data}}'`;
}
fillTemplates();

/* ═════════ DOCUMENT ═════════ */
const dd = state.doc;
$('#doc-md-text').value = dd.md;
$('#doc-html-text').value = dd.html;
let docTimer = 0, docSeq = 0;
function updateDocPreview() {
  clearTimeout(docTimer);
  docTimer = setTimeout(async () => {
    if (state.tab !== 'doc') return;
    const seq = ++docSeq;
    dd.error = null;
    try {
      if (dd.mode === 'md') {
        dd.blocks = dd.md.trim() ? (await api('/api/preview/markdown', { method: 'POST', body: { markdown: dd.md } })).blocks : [];
      } else if (dd.mode === 'html') {
        const blob = dd.html.trim() ? await api('/api/preview/html', { method: 'POST', body: { html: dd.html, dither: $('#doc-dither').value, threshold: Number($('#doc-thr').value) }, blob: true }) : null;
        if (seq !== docSeq) return;
        setPicture(blob);
      } else if (dd.pdf) {
        const blob = await api('/api/preview/pdf', { method: 'POST', body: pdfForm(false), blob: true });
        if (seq !== docSeq) return;
        setPicture(blob);
      } else setPicture(null);
    } catch (e) { if (seq === docSeq) { dd.error = e.message; dd.blocks = []; } }
    if (seq === docSeq) refresh();
  }, 350);
}
function setPicture(blob) {
  if (dd.pictureUrl) URL.revokeObjectURL(dd.pictureUrl);
  dd.pictureUrl = blob ? URL.createObjectURL(blob) : null;
}
function pdfForm(full) {
  const f = new FormData();
  f.append('file', dd.pdf);
  if ($('#pdf-pages').value.trim()) f.append('pages', $('#pdf-pages').value.trim());
  f.append('dither', $('#doc-dither').value);
  f.append('threshold', $('#doc-thr').value);
  if (full) { f.append('cut', $('#opt-cut').checked); f.append('copies', $('#opt-copies').value || 1); }
  return f;
}
$('#doc-md-text').addEventListener('input', (e) => { dd.md = e.target.value; updateDocPreview(); });
$('#doc-html-text').addEventListener('input', (e) => { dd.html = e.target.value; updateDocPreview(); });
$('#doc-dither').addEventListener('change', updateDocPreview);
$('#doc-thr').addEventListener('input', (e) => { $('#doc-thr-v').textContent = e.target.value; updateDocPreview(); });
$('#pdf-pages').addEventListener('input', updateDocPreview);
function setDocMode(mode) {
  dd.mode = mode; dd.error = null; setPicture(null);
  $$('#doc-mode button').forEach((x) => x.classList.toggle('on', x.dataset.v === mode));
  $('#doc-md').hidden = mode !== 'md';
  $('#doc-html').hidden = mode !== 'html';
  $('#doc-pdf').hidden = mode !== 'pdf';
  $('#doc-raster').hidden = mode === 'md';
  updateDocPreview(); refresh();
}
$('#doc-mode').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) setDocMode(b.dataset.v); });
function pickPdf(f) {
  if (!f || f.type !== 'application/pdf') return toast('Això no és un PDF', 'err');
  dd.pdf = f; $('#pdf-name').textContent = f.name; updateDocPreview();
}
const pdfDrop = $('#pdf-drop');
$('#pdf-file').addEventListener('change', (e) => pickPdf(e.target.files[0]));
pdfDrop.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $('#pdf-file').click(); } });
['dragenter', 'dragover'].forEach((ev) => pdfDrop.addEventListener(ev, (e) => { e.preventDefault(); pdfDrop.classList.add('over'); }));
['dragleave', 'drop'].forEach((ev) => pdfDrop.addEventListener(ev, (e) => { e.preventDefault(); pdfDrop.classList.remove('over'); }));
pdfDrop.addEventListener('drop', (e) => pickPdf(e.dataTransfer.files[0]));

/* ═════════ IMATGE ═════════ */
const imgFields = $('#img-fields');
function drawImageFields() {
  imgFields.replaceChildren(renderFields(state.image, refresh, { rebuild: drawImageFields }));
  // el camp "file" ja el cobreix la zona de drop
  imgFields.querySelector('input[type="file"]')?.closest('.fld')?.remove();
}
drawImageFields();
async function loadImageFile(file) {
  if (!file || !file.type.startsWith('image/')) return toast('Això no és una imatge', 'err');
  try { state.image.data = await fileToDataUrl(file); refresh(); toast('Imatge carregada', 'ok'); } catch (e) { toast(e.message, 'err'); }
}
const drop = $('#drop');
$('#img-file').addEventListener('change', (e) => loadImageFile(e.target.files[0]));
drop.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $('#img-file').click(); } });
['dragenter', 'dragover'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', (e) => loadImageFile(e.dataTransfer.files[0]));
window.addEventListener('paste', (e) => {
  const f = [...(e.clipboardData?.files || [])].find((x) => x.type.startsWith('image/'));
  if (f && state.tab === 'image') loadImageFile(f);
});

/* ═════════ CODIS ═════════ */
const codeFields = $('#code-fields');
function drawCodeFields() {
  const b = state.codes[state.codes.kind];
  codeFields.replaceChildren(renderFields(b, refresh));
}
drawCodeFields();
$('#code-kind').addEventListener('click', (e) => {
  const b = e.target.closest('button'); if (!b) return;
  state.codes.kind = b.dataset.v;
  $$('#code-kind button').forEach((x) => x.classList.toggle('on', x === b));
  drawCodeFields(); refresh();
});

/* ═════════ IMPRIMIR ═════════ */
const printBtn = $('#print-btn');
async function doPrint() {
  if (!canPrint() || state.printing) return;
  state.printing = true;
  printBtn.classList.add('busy');
  $('#print-label').textContent = 'Imprimint…';
  refresh();
  const cut = $('#opt-cut').checked, copies = Number($('#opt-copies').value) || 1;
  paper.classList.remove('printing'); void paper.offsetWidth;
  paper.classList.add('printing');
  $('#paper-wrap').classList.add('clip');
  sound.start();
  try {
    const job = await sendPrint(cut, copies);
    toast(job.status === 'done' ? 'Imprès ✔' : 'Treball a la cua…', 'ok');
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    sound.stop();
    setTimeout(() => { paper.classList.remove('printing'); $('#paper-wrap').classList.remove('clip'); }, 400);
    state.printing = false;
    printBtn.classList.remove('busy');
    $('#print-label').textContent = 'Imprimeix';
    refresh();
  }
}
async function sendPrint(cut, copies) {
  if (state.tab === 'doc') {
    if (dd.mode === 'md') return api('/api/print/markdown', { method: 'POST', body: { markdown: dd.md, cut, copies } });
    if (dd.mode === 'html') return api('/api/print/html', { method: 'POST', body: { html: dd.html, dither: $('#doc-dither').value, threshold: Number($('#doc-thr').value), cut, copies } });
    return api('/api/print/pdf', { method: 'POST', body: pdfForm(true) });
  }
  let blocks = currentBlocks();
  if (state.tab === 'ticket' && needsResolve(state.ticket)) {
    const r = await resolveTicket();           // sempre amb les dades actuals
    if (r?.error) throw new Error(r.error);
    blocks = r.blocks;
  }
  return api('/api/print/receipt', { method: 'POST', body: { blocks: JSON.parse(JSON.stringify(blocks)), cut, copies } });
}
printBtn.addEventListener('click', doPrint);

/* ═════════ so d'impressora (WebAudio, opcional) ═════════ */
const sound = (() => {
  let ctx, timer;
  return {
    start() {
      if (!$('#pref-sound').checked) return;
      ctx ||= new (window.AudioContext || window.webkitAudioContext)();
      const buf = ctx.createBuffer(1, ctx.sampleRate * 0.03, ctx.sampleRate);
      const d = buf.getChannelData(0);
      for (let i = 0; i < d.length; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / d.length);
      const tick = () => {
        const s = ctx.createBufferSource(), f = ctx.createBiquadFilter(), g = ctx.createGain();
        s.buffer = buf; f.type = 'bandpass'; f.frequency.value = 1800 + Math.random() * 600; g.gain.value = 0.12;
        s.connect(f).connect(g).connect(ctx.destination); s.start();
      };
      timer = setInterval(tick, 50);
    },
    stop() { clearInterval(timer); },
  };
})();

/* ═════════ toasts ═════════ */
function toast(msg, type = '') {
  const t = Object.assign(document.createElement('div'), { className: `toast ${type}`, textContent: msg });
  $('#toasts').appendChild(t);
  setTimeout(() => { t.classList.add('out'); setTimeout(() => t.remove(), 320); }, type === 'err' ? 5500 : 2600);
}

/* ═════════ estat en viu (SSE) + historial ═════════ */
function applySnapshot(s) {
  const p = s.printer || {};
  const st = $('#status');
  st.dataset.state = p.connected ? 'ok' : 'bad';
  const hw = p.hw || {};
  const warn = !p.connected ? null : hw.paper === 'out' ? ['Sense paper — col·loca un rotllo nou', true]
    : hw.cover ? ['Tapa oberta — tanca-la per imprimir', true]
    : hw.paper === 'low' ? ['Queda poc paper', false] : null;
  const banner = $('#hw-banner');
  banner.hidden = !warn;
  if (warn) { banner.textContent = `⚠ ${warn[0]}`; banner.classList.toggle('bad', warn[1]); }
  if (p.connected && warn) st.dataset.state = 'warn';
  const label = p.mode === 'dummy' ? 'mode prova' : p.connected ? (p.vid ? `connectada · ${p.vid}:${p.pid}` : 'connectada') + (hw.paper === 'out' ? ' · sense paper' : '') : 'desconnectada';
  $('#status-text').textContent = label;
  const working = (s.queue || 0) > 0;
  const qb = $('#queue-badge');
  qb.hidden = !working; qb.textContent = s.queue;
  const led = $('#led');
  led.className = `led ${working ? 'work' : !p.connected ? 'bad' : warn ? (warn[1] ? 'bad' : 'warn') : 'on'}`;
  state.jobs = s.jobs || [];
  renderJobs();
}

function ago(iso) {
  const sec = Math.max(0, (Date.now() - new Date(iso)) / 1000);
  if (sec < 60) return 'ara mateix';
  if (sec < 3600) return `fa ${Math.floor(sec / 60)} min`;
  if (sec < 86400) return `fa ${Math.floor(sec / 3600)} h`;
  return new Date(iso).toLocaleDateString();
}

function renderJobs() {
  const ul = $('#jobs');
  const c = $('#hist-count');
  c.hidden = !state.jobs.length; c.textContent = state.jobs.length;
  if (!state.jobs.length) { ul.innerHTML = '<li class="empty">Encara no s\'ha imprès res.</li>'; return; }
  ul.replaceChildren(...state.jobs.map((j) => {
    const li = document.createElement('li');
    li.innerHTML = '<span class="jstate"></span><div class="jmain"><div class="jtitle"></div><div class="jmeta"></div></div><span class="kind"></span>';
    li.querySelector('.jstate').classList.add(j.status);
    li.querySelector('.jtitle').textContent = j.title || '—';
    const meta = li.querySelector('.jmeta');
    meta.textContent = `${ago(j.created)} · ${(j.size / 1024).toFixed(1)} KB · ${j.status}${j.key ? ` · ${j.key}` : ''}`;
    if (j.error) { const e = document.createElement('span'); e.className = 'e'; e.textContent = ` — ${j.error}`; meta.appendChild(e); }
    li.querySelector('.kind').textContent = j.kind;
    if (j.reprintable && (j.status === 'done' || j.status === 'error') && state.me.perms.some((x) => x === 'print' || x === 'admin')) {
      const b = Object.assign(document.createElement('button'), { className: 'btn sm', textContent: '↻ Reimprimeix' });
      b.addEventListener('click', async () => {
        b.disabled = true;
        try { await api(`/api/jobs/${j.id}/reprint`, { method: 'POST' }); toast('Reimprès ✔', 'ok'); } catch (e) { toast(e.message, 'err'); }
        b.disabled = false;
      });
      li.appendChild(b);
    }
    return li;
  }));
}

let es, poll;
async function connectEvents() {
  es?.close();
  clearInterval(poll);
  let ticket;
  try {
    ({ ticket } = await api('/api/events/ticket', { method: 'POST' }));
  } catch {
    $('#status').dataset.state = 'bad';
    $('#status-text').textContent = 'sense connexió';
    poll = setInterval(async () => {
      try { await api('/api/status'); clearInterval(poll); connectEvents(); } catch { /* segueix */ }
    }, 4000);
    return;
  }
  es = new EventSource(`/api/events?ticket=${encodeURIComponent(ticket)}`);
  es.onmessage = (m) => { try { applySnapshot(JSON.parse(m.data)); } catch { /* ignora */ } };
  es.onerror = () => {
    $('#status').dataset.state = 'bad';
    $('#status-text').textContent = 'sense connexió';
    es.close();
    // reintent suau + comprovació de clau
    clearInterval(poll);
    poll = setInterval(async () => {
      try { await api('/api/status'); clearInterval(poll); connectEvents(); } catch { /* segueix */ }
    }, 4000);
  };
}

/* ═════════ ESTAT / CONFIG ═════════ */
async function loadStatus() {
  try {
    const s = await api('/api/status');
    Object.assign(cfg, { cols: s.config.cols, cols_b: s.config.cols_b, dots: s.config.dots });
    const p = s.printer;
    const rows = [
      ['Versió', s.version], ['Mode', s.config.mode],
      ['Impressora', p.connected ? 'connectada' : 'desconnectada'],
      ['Dispositiu USB', p.vid ? `${p.vid}:${p.pid}` : (p.device || '—')],
      ['Columnes', `${s.config.cols} (A) / ${s.config.cols_b} (B)`], ['Amplada', `${s.config.dots} punts · 80 mm`],
      ['Codepage', s.config.codepage], ['Autenticació', s.config.auth ? 'API key' : 'desactivada'],
      ['Cua', s.queue], ['Actiu des de fa', `${Math.floor(s.uptime / 60)} min`],
    ];
    if (p.error) rows.push(['Últim error', p.error]);
    if (p.hw) rows.push(['Paper', { ok: 'correcte', low: 'queda poc', out: 'sense paper', unknown: 'desconegut' }[p.hw.paper] || '—'], ['Tapa', p.hw.cover ? 'oberta' : 'tancada']);
    rows.push(['Sessió', `${state.me.name} (${state.me.perms.join(', ')})`], ['Impresos', `${s.stats.printed} · errors ${s.stats.errors}`]);
    $('#kv').replaceChildren(...rows.flatMap(([k, v]) => {
      const dt = Object.assign(document.createElement('dt'), { textContent: k });
      const dd = Object.assign(document.createElement('dd'), { textContent: v });
      return [dt, dd];
    }));
  } catch (e) { toast(e.message, 'err'); }
}

/* ═════════ claus d'accés (admin) ═════════ */
async function loadKeys() {
  const box = $('#keys-box');
  box.hidden = !isAdmin();
  if (!isAdmin()) return;
  try {
    const keys = await api('/api/keys');
    $('#keys-list').replaceChildren(...(keys.length ? keys.map((k) => {
      const li = document.createElement('li');
      li.innerHTML = '<div class="jmain"><div class="jtitle"></div><div class="jmeta"></div></div>';
      li.querySelector('.jtitle').textContent = k.name;
      li.querySelector('.jmeta').textContent = `${k.perms.join(' · ')} — creada ${ago(k.created)}${k.last_used ? `, usada ${ago(k.last_used)}` : ', sense usar'}`;
      const b = Object.assign(document.createElement('button'), { className: 'btn sm danger', textContent: 'Revoca' });
      b.addEventListener('click', async () => {
        if (!confirm(`Revocar la clau «${k.name}»? Les apps que la usin deixaran de funcionar.`)) return;
        try { await api(`/api/keys/${k.id}`, { method: 'DELETE' }); loadKeys(); } catch (e) { toast(e.message, 'err'); }
      });
      li.appendChild(b);
      return li;
    }) : [Object.assign(document.createElement('li'), { className: 'empty', textContent: 'Cap clau creada. La clau mestra del .env sempre funciona.' })]));
  } catch (e) { toast(e.message, 'err'); }
}
$('#key-create').addEventListener('click', async () => {
  const name = $('#key-name').value.trim();
  const perms = ['print', 'read', 'admin'].filter((p) => $(`#kp-${p}`).checked);
  if (!name || !perms.length) return toast('Posa un nom i almenys un permís', 'err');
  try {
    const k = await api('/api/keys', { method: 'POST', body: { name, perms } });
    const pre = $('#key-new');
    pre.hidden = false;
    pre.textContent = `Clau «${k.name}» (${k.perms.join(', ')}) — copia-la ara, no es tornarà a mostrar:\n${k.key}`;
    $('#key-name').value = '';
    loadKeys();
  } catch (e) { toast(e.message, 'err'); }
});

for (const [id, path, body, msg] of [
  ['act-test', '/api/print/test', undefined, 'Pàgina de prova enviada'],
  ['act-feed', '/api/feed', { lines: 5 }, 'Paper avançat'],
  ['act-cut', '/api/cut', {}, 'Tall enviat'],
  ['act-drawer', '/api/drawer', {}, 'Calaix obert'],
]) {
  $(`#${id}`).addEventListener('click', async (e) => {
    e.currentTarget.disabled = true;
    try { await api(path, { method: 'POST', body }); toast(msg, 'ok'); } catch (err) { toast(err.message, 'err'); }
    e.currentTarget.disabled = false;
  });
}

$('#key-input').value = getKey();
$('#key-save').addEventListener('click', async () => { setKey($('#key-input').value); await loadMe(); connectEvents(); loadStatus(); loadServerTemplates(); toast('Clau desada', 'ok'); });

const dlg = $('#key-dialog');
window.addEventListener('need-key', () => { if (!dlg.open) dlg.showModal(); });
dlg.addEventListener('close', () => {
  if ($('#dlg-key').value) { setKey($('#dlg-key').value); $('#key-input').value = getKey(); loadMe().then(() => { connectEvents(); loadStatus(); loadServerTemplates(); }); }
});

/* preferències */
const prefSound = $('#pref-sound'), prefLight = $('#pref-light');
prefSound.checked = localStorage.getItem('tp_sound') === '1';
prefLight.checked = localStorage.getItem('tp_theme') === 'light';
const applyTheme = () => { document.documentElement.dataset.theme = prefLight.checked ? 'light' : 'dark'; };
applyTheme();
prefSound.addEventListener('change', () => localStorage.setItem('tp_sound', prefSound.checked ? '1' : '0'));
prefLight.addEventListener('change', () => { localStorage.setItem('tp_theme', prefLight.checked ? 'light' : 'dark'); applyTheme(); });

$('#curl-example').textContent =
`curl -X POST ${location.origin}/api/print/text \\
  -H "X-API-Key: <la-teva-clau>" \\
  -H "Content-Type: application/json" \\
  -d '{"text": "Hola des de la xarxa!", "align": "center", "bold": true}'`;

/* ═════════ arrencada ═════════ */
async function loadMe() {
  try { state.me = await api('/api/me'); } catch { /* 401: s'obre el diàleg */ }
  if (isAdmin() && state.tab === 'settings') loadKeys();
}

(async function init() {
  const start = location.hash.slice(1);
  setTab(['quick', 'ticket', 'image', 'doc', 'codes', 'history', 'settings'].includes(start) ? start : 'quick');
  await loadMe();
  loadServerTemplates();
  try {
    const s = await api('/api/status');
    Object.assign(cfg, { cols: s.config.cols, cols_b: s.config.cols_b, dots: s.config.dots });
    refresh();
  } catch { /* si és 401 s'obre el diàleg */ }
  connectEvents();
})();
window.addEventListener('resize', () => setTab(state.tab));
