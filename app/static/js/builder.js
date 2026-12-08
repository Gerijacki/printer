// Definició dels tipus de bloc, generador de formularis i constructor amb drag & drop.
import { fileToDataUrl } from './preview.js';

const ALIGN = [['left', 'Esquerra'], ['center', 'Centre'], ['right', 'Dreta']];
const SIZES = [1, 2, 3, 4, 5, 6, 7, 8].map((n) => [n, `${n}×`]);

export const TYPES = {
  text: {
    label: 'Text', glyph: 'Aa',
    make: () => ({ type: 'text', text: 'Text', align: 'left', font: 'a', bold: false, underline: 0, width: 1, height: 1, invert: false, wrap: true }),
    fields: [
      { k: 'text', kind: 'area', label: 'Contingut', full: true },
      { k: 'align', kind: 'sel', label: 'Alineació', opts: ALIGN },
      { k: 'font', kind: 'sel', label: 'Font', opts: [['a', 'A (normal)'], ['b', 'B (petita)']] },
      { k: 'width', kind: 'sel', label: 'Amplada', opts: SIZES, num: true },
      { k: 'height', kind: 'sel', label: 'Alçada', opts: SIZES, num: true },
      { k: 'underline', kind: 'sel', label: 'Subratllat', opts: [[0, 'No'], [1, 'Simple'], [2, 'Doble']], num: true },
      { k: 'bold', kind: 'chk', label: 'Negreta' },
      { k: 'invert', kind: 'chk', label: 'Invertit' },
    ],
    summary: (b) => b.text.split('\n')[0],
  },
  columns: {
    label: 'Columnes', glyph: '⇆',
    make: () => ({ type: 'columns', left: 'Article', right: '0,00 €', fill: '.', font: 'a', bold: false, width: 1, height: 1 }),
    fields: [
      { k: 'left', kind: 'text', label: 'Esquerra' },
      { k: 'right', kind: 'text', label: 'Dreta' },
      { k: 'fill', kind: 'text', label: 'Farciment', max: 1 },
      { k: 'font', kind: 'sel', label: 'Font', opts: [['a', 'A'], ['b', 'B']] },
      { k: 'width', kind: 'sel', label: 'Mida', opts: SIZES, num: true },
      { k: 'bold', kind: 'chk', label: 'Negreta' },
    ],
    summary: (b) => `${b.left} ${b.fill}${b.fill} ${b.right}`,
  },
  line: {
    label: 'Línia', glyph: '──',
    make: () => ({ type: 'line', char: '-', font: 'a' }),
    fields: [
      { k: 'char', kind: 'text', label: 'Caràcter', max: 1 },
      { k: 'font', kind: 'sel', label: 'Font', opts: [['a', 'A'], ['b', 'B']] },
    ],
    summary: (b) => b.char.repeat(10),
  },
  qr: {
    label: 'Codi QR', glyph: '▦',
    make: () => ({ type: 'qr', data: 'https://', size: 6, ec: 'M', align: 'center', native: false }),
    fields: [
      { k: 'data', kind: 'area', label: 'Contingut', full: true },
      { k: 'size', kind: 'range', label: 'Mida', min: 1, max: 16 },
      { k: 'ec', kind: 'sel', label: 'Correcció', opts: [['L', 'L · 7%'], ['M', 'M · 15%'], ['Q', 'Q · 25%'], ['H', 'H · 30%']] },
      { k: 'align', kind: 'sel', label: 'Alineació', opts: ALIGN },
    ],
    summary: (b) => b.data,
  },
  barcode: {
    label: 'Codi de barres', glyph: '▮▯▮',
    make: () => ({ type: 'barcode', data: '123456789012', kind: 'CODE128', height: 80, width: 3, text_pos: 'BELOW', align: 'center' }),
    fields: [
      { k: 'data', kind: 'text', label: 'Valor', full: true },
      { k: 'kind', kind: 'sel', label: 'Tipus', opts: ['CODE128', 'CODE39', 'EAN13', 'EAN8', 'UPC-A', 'UPC-E', 'ITF', 'NW7', 'CODE93'].map((x) => [x, x]) },
      { k: 'text_pos', kind: 'sel', label: 'Text', opts: [['BELOW', 'A sota'], ['ABOVE', 'A sobre'], ['BOTH', 'Tots dos'], ['OFF', 'Cap']] },
      { k: 'height', kind: 'range', label: 'Alçada', min: 20, max: 200 },
      { k: 'width', kind: 'range', label: 'Gruix', min: 2, max: 6 },
      { k: 'align', kind: 'sel', label: 'Alineació', opts: ALIGN },
    ],
    summary: (b) => `${b.kind} ${b.data}`,
  },
  image: {
    label: 'Imatge', glyph: '▣',
    make: () => ({ type: 'image', data: '', width_pct: 100, dither: 'floyd', threshold: 128, align: 'center', invert: false }),
    fields: [
      { k: 'data', kind: 'file', label: 'Fitxer', full: true },
      { k: 'width_pct', kind: 'range', label: 'Amplada %', min: 10, max: 100, step: 5 },
      { k: 'dither', kind: 'sel', label: 'Tramat', opts: [['floyd', 'Difús (fotos)'], ['threshold', 'Llindar (logos)']] },
      { k: 'threshold', kind: 'range', label: 'Llindar', min: 20, max: 235 },
      { k: 'align', kind: 'sel', label: 'Alineació', opts: ALIGN },
      { k: 'invert', kind: 'chk', label: 'Invertit' },
    ],
    summary: (b) => (b.data ? `${b.width_pct}%` : 'sense imatge'),
  },
  feed: {
    label: 'Espai', glyph: '↕',
    make: () => ({ type: 'feed', lines: 2 }),
    fields: [{ k: 'lines', kind: 'range', label: 'Línies', min: 1, max: 20 }],
    summary: (b) => `${b.lines} línies`,
  },
  cut: {
    label: 'Tall', glyph: '✂',
    make: () => ({ type: 'cut', mode: 'partial', feed: null }),
    fields: [{ k: 'mode', kind: 'sel', label: 'Tipus', opts: [['partial', 'Parcial'], ['full', 'Complet']] }],
    summary: (b) => b.mode,
  },
  repeat: {
    label: 'Repeteix', glyph: '↻',
    make: () => ({ type: 'repeat', items: 'linies', as: 'l', blocks: [
      { type: 'columns', left: '{{ l.nom }}', right: '{{ l.preu | money }}', fill: '.', font: 'a', bold: false, width: 1, height: 1 }] }),
    fields: [
      { k: 'items', kind: 'text', label: 'Llista (variable)' },
      { k: 'as', kind: 'text', label: 'Nom de cada element' },
      { k: 'blocks', kind: 'children', label: 'Blocs per a cada element' },
    ],
    summary: (b) => `per cada ${b.as} de ${b.items}`,
  },
  drawer: {
    label: 'Calaix', glyph: '⎍',
    make: () => ({ type: 'drawer', pin: 2 }),
    fields: [{ k: 'pin', kind: 'sel', label: 'Pin', opts: [[2, '2'], [5, '5']], num: true }],
    summary: (b) => `pin ${b.pin}`,
  },
};

/* ───────── generador de camps ───────── */
let uid = 0;
export function renderFields(block, onChange, opts = {}) {
  const { rebuild } = opts;
  const spec = TYPES[block.type];
  const wrap = document.createElement('div');
  wrap.className = 'fields';
  for (const f of spec.fields) {
    const id = `f${++uid}`;
    const box = document.createElement('div');
    box.className = `fld${f.full ? ' full' : ''}${f.kind === 'chk' ? ' check' : ''}${f.kind === 'range' ? ' range' : ''}`;
    let input;
    const label = document.createElement('label');
    label.htmlFor = id;
    label.textContent = f.label;
    const set = (v) => { block[f.k] = v; onChange(f.k); };

    if (f.kind === 'area') {
      input = document.createElement('textarea');
      input.rows = 3; input.spellcheck = false;
      input.value = block[f.k] ?? '';
      input.addEventListener('input', () => set(input.value));
    } else if (f.kind === 'text') {
      input = document.createElement('input');
      input.type = 'text'; input.spellcheck = false;
      if (f.max) input.maxLength = f.max;
      input.value = block[f.k] ?? '';
      input.addEventListener('input', () => set(input.value || (f.max ? ' ' : '')));
    } else if (f.kind === 'sel') {
      input = document.createElement('select');
      for (const [v, t] of f.opts) {
        const o = document.createElement('option');
        o.value = v; o.textContent = t;
        input.appendChild(o);
      }
      input.value = block[f.k];
      input.addEventListener('change', () => set(f.num ? Number(input.value) : input.value));
    } else if (f.kind === 'chk') {
      input = document.createElement('input');
      input.type = 'checkbox';
      input.checked = !!block[f.k];
      input.addEventListener('change', () => set(input.checked));
      box.append(input, label);
      wrap.appendChild(box);
      input.id = id;
      continue;
    } else if (f.kind === 'range') {
      input = document.createElement('input');
      input.type = 'range'; input.min = f.min; input.max = f.max; input.step = f.step || 1;
      input.value = block[f.k];
      const rv = document.createElement('span');
      rv.className = 'rv'; rv.textContent = block[f.k];
      label.appendChild(rv);
      input.addEventListener('input', () => { rv.textContent = input.value; set(Number(input.value)); });
    } else if (f.kind === 'children') {
      const holder = document.createElement('div');
      holder.className = 'nested';
      const list = document.createElement('div');
      list.className = 'blocks';
      const pal = document.createElement('div');
      pal.className = 'palette';
      holder.append(list, pal);
      mountBuilder(list, pal, block[f.k], () => onChange(f.k), { nested: true });
      box.className = 'fld full';
      box.append(label, holder);
      wrap.appendChild(box);
      continue;
    } else if (f.kind === 'file') {
      input = document.createElement('input');
      input.type = 'file'; input.accept = 'image/*';
      input.addEventListener('change', async () => {
        if (!input.files[0]) return;
        try { set(await fileToDataUrl(input.files[0])); } catch (e) { alert(e.message); }
        rebuild?.();
      });
    }
    input.id = id;
    box.append(label, input);
    wrap.appendChild(box);
  }
  if (block.type !== undefined && TYPES[block.type] && !opts.noIf) {
    const id = `f${++uid}`;
    const box = document.createElement('div');
    box.className = 'fld full cond';
    const label = Object.assign(document.createElement('label'), { htmlFor: id, textContent: 'Només si… (opcional, p.ex. descompte > 0)' });
    const input = Object.assign(document.createElement('input'), { id, type: 'text', spellcheck: false, value: block.if ?? '' });
    input.addEventListener('input', () => { if (input.value.trim()) block.if = input.value; else delete block.if; onChange('if'); });
    box.append(label, input);
    wrap.appendChild(box);
  }
  return wrap;
}

/* ───────── constructor de tiquet ───────── */
export function mountBuilder(root, palette, doc, onChange, { nested = false } = {}) {
  const collapsed = new WeakSet();
  let dragFrom = -1;

  function summary(b) {
    try { return TYPES[b.type].summary(b) || ''; } catch { return ''; }
  }

  function draw() {
    root.replaceChildren();
    doc.forEach((b, i) => {
      const spec = TYPES[b.type];
      const card = document.createElement('div');
      card.className = 'block' + (collapsed.has(b) ? ' collapsed' : '');
      const head = document.createElement('div');
      head.className = 'block-head';
      head.innerHTML = '<span class="grip" title="Arrossega" aria-hidden="true">⋮⋮</span>';
      const glyph = Object.assign(document.createElement('span'), { className: 'glyph', textContent: spec.glyph });
      const title = Object.assign(document.createElement('span'), { className: 'block-title', textContent: spec.label });
      const sum = Object.assign(document.createElement('span'), { className: 'block-sum', textContent: summary(b) });
      const mk = (txt, cls, t, fn) => {
        const x = Object.assign(document.createElement('button'), { className: `ibtn ${cls}`, textContent: txt, title: t, type: 'button' });
        x.addEventListener('click', (e) => { e.stopPropagation(); fn(); });
        return x;
      };
      head.append(glyph, title, sum,
        mk('↑', '', 'Amunt', () => move(i, i - 1)),
        mk('↓', '', 'Avall', () => move(i, i + 1)),
        mk('⧉', '', 'Duplica', () => { doc.splice(i + 1, 0, structuredClone(b)); draw(); onChange(); }),
        mk('✕', 'del', 'Elimina', () => { doc.splice(i, 1); draw(); onChange(); }));
      head.addEventListener('click', () => { collapsed.has(b) ? collapsed.delete(b) : collapsed.add(b); card.classList.toggle('collapsed'); });

      const body = document.createElement('div');
      body.className = 'block-body';
      body.appendChild(renderFields(b, () => { sum.textContent = summary(b); onChange(); }, { rebuild: () => { draw(); onChange(); } }));
      card.append(head, body);

      // drag & drop (només des del grip)
      const grip = head.querySelector('.grip');
      grip.addEventListener('pointerdown', () => { card.draggable = true; });
      card.addEventListener('dragend', () => { card.draggable = false; card.classList.remove('dragging'); root.querySelectorAll('.over').forEach((x) => x.classList.remove('over')); });
      card.addEventListener('dragstart', (e) => { dragFrom = i; card.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(i)); });
      card.addEventListener('dragover', (e) => { if (dragFrom < 0) return; e.preventDefault(); card.classList.add('over'); });
      card.addEventListener('dragleave', () => card.classList.remove('over'));
      card.addEventListener('drop', (e) => { e.preventDefault(); const from = dragFrom; dragFrom = -1; move(from, i); });
      root.appendChild(card);
    });
    if (!doc.length) {
      const e = document.createElement('p');
      e.className = 'hint';
      e.textContent = 'Tiquet buit. Afegeix un bloc amb els botons de sota.';
      root.appendChild(e);
    }
  }

  function move(from, to) {
    if (from < 0 || to < 0 || to >= doc.length || from === to) return;
    const [x] = doc.splice(from, 1);
    doc.splice(to, 0, x);
    draw(); onChange();
  }

  palette.replaceChildren();
  for (const [type, spec] of Object.entries(TYPES)) {
    if (nested && (type === 'repeat' || type === 'cut' || type === 'drawer')) continue;
    const btn = document.createElement('button');
    btn.className = 'btn sm'; btn.type = 'button';
    btn.innerHTML = `<span class="glyph">${spec.glyph}</span>${spec.label}`;
    btn.addEventListener('click', () => {
      doc.push(spec.make());
      draw(); onChange();
      root.lastElementChild?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    });
    palette.appendChild(btn);
  }

  draw();
  return { redraw: draw };
}

/* ───────── plantilles ───────── */
export const BUILTIN_TEMPLATES = {
  'Tiquet cafeteria': [
    { type: 'text', text: 'CAFÈ DEL BARRI', align: 'center', font: 'a', bold: true, underline: 0, width: 2, height: 2, invert: false, wrap: true },
    { type: 'text', text: 'Carrer Major, 12 · Girona\nTel. 972 00 00 00', align: 'center', font: 'b', bold: false, underline: 0, width: 1, height: 1, invert: false, wrap: true },
    { type: 'line', char: '=', font: 'a' },
    { type: 'columns', left: 'Cafè amb llet', right: '1,50 €', fill: '.', font: 'a', bold: false, width: 1, height: 1 },
    { type: 'columns', left: 'Croissant', right: '1,20 €', fill: '.', font: 'a', bold: false, width: 1, height: 1 },
    { type: 'line', char: '-', font: 'a' },
    { type: 'columns', left: 'TOTAL', right: '2,70 €', fill: ' ', font: 'a', bold: true, width: 2, height: 1 },
    { type: 'feed', lines: 1 },
    { type: 'qr', data: 'https://example.com/gracies', size: 5, ec: 'M', align: 'center', native: false },
    { type: 'text', text: 'Gràcies per la teva visita!', align: 'center', font: 'a', bold: false, underline: 0, width: 1, height: 1, invert: false, wrap: true },
  ],
  'Nota / recordatori': [
    { type: 'text', text: ' RECORDATORI ', align: 'center', font: 'a', bold: true, underline: 0, width: 2, height: 2, invert: true, wrap: true },
    { type: 'feed', lines: 1 },
    { type: 'text', text: 'Escriu aquí la nota…', align: 'left', font: 'a', bold: false, underline: 0, width: 1, height: 1, invert: false, wrap: true },
  ],
  'Albarà (amb dades)': [
    { type: 'text', text: 'ALBARÀ {{ num }}', align: 'center', font: 'a', bold: true, underline: 0, width: 2, height: 2, invert: false, wrap: true },
    { type: 'text', text: '{{ data | date(\'%d/%m/%Y\') }} · {{ client }}', align: 'center', font: 'a', bold: false, underline: 0, width: 1, height: 1, invert: false, wrap: true },
    { type: 'line', char: '=', font: 'a' },
    { type: 'repeat', items: 'linies', as: 'l', blocks: [
      { type: 'columns', left: '{{ l.q }} x {{ l.nom }}', right: '{{ (l.q * l.preu) | money }}', fill: '.', font: 'a', bold: false, width: 1, height: 1 }] },
    { type: 'line', char: '-', font: 'a' },
    { type: 'columns', left: 'TOTAL', right: '{{ total | money }}', fill: ' ', font: 'a', bold: true, width: 2, height: 1 },
    { type: 'text', text: ' Pagament pendent ', align: 'center', font: 'a', bold: false, underline: 0, width: 1, height: 1, invert: true, wrap: true, if: 'pendent' },
    { type: 'qr', data: 'https://exemple.com/albara/{{ num }}', size: 5, ec: 'M', align: 'center', native: false },
  ],
  'Etiqueta amb barres': [
    { type: 'text', text: 'PRODUCTE', align: 'center', font: 'a', bold: true, underline: 0, width: 2, height: 2, invert: false, wrap: true },
    { type: 'barcode', data: '8412345678905', kind: 'EAN13', height: 90, width: 3, text_pos: 'BELOW', align: 'center' },
  ],
};

export const BUILTIN_SAMPLES = {
  'Albarà (amb dades)': {
    num: 'A-0042', client: 'Maria', data: 'now', total: 14.7, pendent: true,
    linies: [{ q: 2, nom: 'Cafè', preu: 1.5 }, { q: 1, nom: 'Pastís', preu: 11.7 }],
  },
};

const LS = 'tp_templates';
export const loadUserTemplates = () => { try { return JSON.parse(localStorage.getItem(LS)) || {}; } catch { return {}; } };
export const saveUserTemplates = (t) => localStorage.setItem(LS, JSON.stringify(t));
