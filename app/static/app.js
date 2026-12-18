// Shared helpers + app shell (sidebar, top bar) + scan pop-up.
const $ = id => document.getElementById(id);
async function api(path, opts) {
  const r = await fetch('/api' + path, opts);
  if (r.status === 401 && !location.pathname.endsWith('/login.html')) { location.replace('/login.html'); throw new Error('Not signed in'); }
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}
function ago(iso) {
  const m = Math.round((Date.now() - new Date(iso)) / 60000);
  return m < 1 ? 'just now' : m < 60 ? m + ' min ago' : m < 1440 ? Math.round(m / 60) + ' h ago' : Math.round(m / 1440) + ' d ago';
}
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const LABEL = { in_stock: 'In stock', low: 'Low stock', empty: 'Empty', misplaced: 'Misplaced', unknown: 'Unknown' };
const PILL = { in_stock: 'ok', low: 'amber', empty: 'red', misplaced: 'mint', critical: 'red', high: 'amber', medium: 'mint' };
const SEV = { critical: 'Critical', high: 'High', medium: 'Medium' };
const pill = (k, text) => `<span class="pill ${PILL[k] || 'mint'}">${text || LABEL[k] || SEV[k] || k}</span>`;
const aisleName = a => `Aisle ${String(a.aisle).padStart(2, '0')} · ${a.category}`;

function layout(active, title, crumb) {
  const nav = [['index', 'Dashboard'], ['robot', 'Robot monitoring'], ['shelves', 'Shelf monitoring'], ['alerts', 'Alerts'], ['reports', 'Reports']];
  const date = new Date().toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
  document.title = title + ' · ShelfSense';
  $('app').innerHTML = `<div class="shell"><aside class="side">
    <div class="brand"><div class="logo"></div><div><b>ShelfSense</b><small>RETAIL INTELLIGENCE</small></div></div>
    <div class="sec">WORKSPACE</div>${nav.map(([p, t]) => `<a href="/${p}.html" class="${p === active ? 'on' : ''}">${t}</a>`).join('')}
    <div class="sec">PREFERENCES</div><a href="/settings.html" class="${active === 'settings' ? 'on' : ''}">Settings</a><a href="/help.html" class="${active === 'help' ? 'on' : ''}">Help centre</a>
    <a href="/login.html" id="signout">Sign out</a>
    <div class="user"><div class="avatar"></div><div><b>${esc(localStorage.getItem('name') || 'Admin')}</b><small>Central Store</small></div></div></aside>
    <div class="main"><header class="top"><div><div class="crumb">${crumb}</div><h1>${title}</h1></div>
    <div class="r"><select><option>Central Store</option></select><div class="avatar sm"></div><span>${date}</span></div></header>
    <main class="content" id="page"></main></div></div>`;
  $('signout').onclick = async e => { e.preventDefault(); localStorage.removeItem('name'); await fetch('/api/logout', { method: 'POST' }); location.href = '/login.html'; };
  return $('page');
}

function modal(html) {
  const m = document.createElement('div'); m.className = 'modal';
  m.innerHTML = `<div class="sheet"><button class="x" aria-label="Close">×</button>${html}</div>`;
  m.onclick = e => { if (e.target === m || e.target.classList.contains('x')) m.remove(); };
  document.body.appendChild(m); return m;
}

// ---- scanning helpers (used by the pop-up and the robot camera) ----
async function shelfOptions() {
  const all = await api('/shelves'), saved = localStorage.getItem('shelf');
  return all.map(s => `<option value="${s.id}"${String(s.id) === saved ? ' selected' : ''}>${aisleName(s)} · ${esc(s.product)} (${s.code})</option>`).join('');
}
let CATALOG = null;
async function catalog() { if (!CATALOG) { try { CATALOG = (await api('/items')).catalog; } catch (e) { CATALOG = []; } } return CATALOG; }
async function itemOptions() { try { return (await api('/items')).items.map(i => `<option value="${i}">`).join(''); } catch (e) { return ''; } }
const icon = key => ((CATALOG || []).find(c => c.key === key) || {}).icon || (key === 'unknown' ? '📦' : '•');
const nice = key => key ? String(key).replace(/_/g, ' ') : 'any item';
const STATE = { ok: 'In stock', low: 'Low', empty: 'Empty', misplaced: 'Misplaced' };

// ---- full standing shelf drawing (rows x slots) ----
function shelfZones(d) {
  if (d.zones && d.zones.length && d.zones[0].row !== undefined && d.zones[0].capacity !== undefined) return d.zones;
  // no AI scan yet: draw the planogram, filled in proportion to the latest stock level
  const rows = d.rows || 1, cols = d.sections || 1, plan = d.planogram || [];
  const per = Math.max(1, Math.round((d.total || 12) / (rows * cols))), ratio = d.total ? (d.occupied || 0) / d.total : 0;
  const out = [];
  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
    const exp = (plan[r] || [])[c] || null, n = Math.round(per * ratio + ((r * cols + c) % 3 === 0 ? -0.4 : 0.3));
    const count = Math.max(0, Math.min(per, n));
    out.push({ row: r, col: c, expected: exp, label: count ? (exp || 'unknown') : 'empty', count, capacity: per, state: !count ? 'empty' : count < per / 2 ? 'low' : 'ok', estimated: true });
  }
  return out;
}
function shelfView(d) {
  const zs = shelfZones(d), rows = Math.max(...zs.map(z => z.row)) + 1, cols = Math.max(...zs.map(z => z.col)) + 1;
  let h = `<div class="rack" style="--cols:${cols}">`;
  for (let r = 0; r < rows; r++) {
    h += '<div class="board">';
    for (const z of zs.filter(z => z.row === r).sort((a, b) => a.col - b.col)) {
      const cap = Math.min(z.capacity || 1, 10), n = Math.min(z.count || 0, cap), shown = z.state === 'misplaced' ? (z.wrong && z.wrong[0]) || z.label : (z.label !== 'empty' ? z.label : z.expected);
      const items = Array.from({ length: cap }, (_, i) => `<i class="${i < n ? '' : 'ghost'}">${icon(i < n ? (z.state === 'misplaced' ? shown : z.label === 'empty' ? z.expected : z.label) : z.expected)}</i>`).join('');
      const bad = z.state === 'misplaced' ? `<i class="wrong">${icon(shown)}</i>` : '';
      h += `<div class="slot s-${z.state}" title="${esc(STATE[z.state] || z.state)} · expected ${esc(nice(z.expected))} · found ${esc(Object.entries(z.found || {}).map(([k, v]) => nice(k) + ' ×' + v).join(', ') || nice(z.label))}">
        <div class="goods">${bad}${items}</div><div class="tag"><b>${esc(nice(z.expected || (z.label !== 'empty' ? z.label : '')))}</b><span>${z.count ?? 0}/${z.capacity ?? 1}</span></div></div>`;
    }
    h += '</div>';
  }
  return h + `</div><div class="legend"><span class="s-ok">In stock</span><span class="s-low">Low</span><span class="s-empty">Empty</span><span class="s-misplaced">Misplaced</span>${zs[0] && zs[0].estimated ? '<em>No AI scan yet: showing the planogram filled to the last stock level</em>' : ''}</div>`;
}

async function runScan({ mode, shelf, blob, name, expected, zones, facings, rows, sections }) {
  localStorage.setItem('shelf', shelf);
  const fd = new FormData(); fd.append('shelf_id', shelf); fd.append('file', blob, name || 'capture.jpg');
  const rec = mode === 'recognise', ai = mode === 'ai';
  if (rec) { fd.append('expected', expected || ''); fd.append('zones', zones || 4); }
  if (mode === 'check') { fd.append('facings', facings || 0); fd.append('rows', rows || 0); }
  if (ai) { fd.append('rows', rows || 0); fd.append('sections', sections || 0); }
  const r = await api(ai ? '/scans/ai' : rec ? '/scans/recognize' : '/scans', { method: 'POST', body: fd });
  const found = r.found || {}; if (!r.found) (r.detections || []).forEach(d => found[d.label] = (found[d.label] || 0) + 1);
  let text = `${LABEL[r.scan.status]}: ${r.scan.occupied}/${r.scan.total} ${rec ? 'zones' : 'facings'}`;
  if (rec || ai) text += ' · Found: ' + (Object.entries(found).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${nice(k)} ×${v}`).join(', ') || 'nothing');
  if (r.misplaced) text += ' · Misplaced: ' + r.misplaced.message;
  if (r.alert) text += ' · Alert: ' + r.alert.message;
  if (r.note) text += ' · Note: ' + r.note;
  return { r, text };
}

async function openScan(onDone) {
  const m = modal(`<h2>New scan</h2><p class="muted sm">Upload a shelf photo to update its status.</p>
    <div class="tabs"><button class="chip on" data-m="ai">AI shelf scan</button><button class="chip" data-m="check">Stock check</button><button class="chip" data-m="recognise">Recognise items</button></div>
    <p class="muted sm" id="m-help"></p>
    <label>Shelf<select id="m-shelf"></select></label>
    <div id="m-ai" class="fields" style="margin-top:10px"><label>Rows (shelf boards)<input id="m-rows" type="number" min="1" max="12"></label><label>Slots per row<input id="m-secs" type="number" min="1" max="12"></label></div>
    <div id="m-chk" class="fields" style="margin-top:10px" hidden><label>Rows<input id="m-crows" type="number" min="1" max="12"></label><label>Facings per row<input id="m-fac" type="number" min="1" max="48"></label></div>
    <div id="m-rec" hidden><label>Expected item<input id="m-exp" list="m-items" placeholder="e.g. pringles"></label><datalist id="m-items"></datalist>
      <label>Zones (product slots across the photo)<input id="m-zones" type="number" min="1" max="24" value="4"></label></div>
    <label>Photo<input type="file" id="m-file" accept="image/*"></label>
    <button class="btn" id="m-go">Analyse</button><p id="m-out" class="muted sm" style="margin-top:12px"></p><img id="m-img" class="shot" hidden>`);
  const HELP = { ai: 'The AI model finds every product on a full shelf and checks each slot against the shelf\'s planogram (Settings).', check: 'Fast colour/edge check: each cell of a rows × facings grid is occupied or empty. No item names.', recognise: 'Matches your reference photos in refs/ (plus banana/apple colour rules) in vertical zones.' };
  let mode = 'ai', shelves = [];
  const all = await api('/shelves'); shelves = all;
  $('m-shelf').innerHTML = await shelfOptions(); $('m-items').innerHTML = await itemOptions();
  const fill = () => { const sh = shelves.find(x => String(x.id) === $('m-shelf').value) || {}; $('m-rows').value = sh.rows || 1; $('m-secs').value = sh.sections || 1; $('m-crows').value = sh.rows || 1; $('m-fac').value = sh.facings || 12; };
  const show = () => { $('m-help').textContent = HELP[mode]; $('m-ai').hidden = mode !== 'ai'; $('m-chk').hidden = mode !== 'check'; $('m-rec').hidden = mode !== 'recognise'; };
  fill(); show(); $('m-shelf').onchange = fill;
  m.querySelector('.tabs').onclick = e => { const b = e.target.closest('[data-m]'); if (!b) return;
    mode = b.dataset.m; m.querySelectorAll('.tabs .chip').forEach(c => c.classList.toggle('on', c === b)); show(); };
  $('m-go').onclick = async () => {
    const f = $('m-file').files[0]; if (!f) { $('m-out').textContent = 'Choose a photo first.'; return; }
    $('m-out').textContent = mode === 'ai' ? 'Analysing (first AI scan loads the model, give it ~10 s)...' : 'Analysing...'; $('m-go').disabled = true;
    try {
      const { r, text } = await runScan({ mode, shelf: $('m-shelf').value, blob: f, name: f.name, expected: $('m-exp').value.trim(), zones: $('m-zones').value,
        facings: $('m-fac').value, rows: mode === 'check' ? $('m-crows').value : $('m-rows').value, sections: $('m-secs').value });
      $('m-out').textContent = text; $('m-img').src = `/api/scans/${r.scan.id}/image?t=${Date.now()}`; $('m-img').hidden = false; $('m-img').onerror = () => $('m-img').hidden = true;
      if (onDone) onDone();
    } catch (err) { $('m-out').textContent = 'Error: ' + err.message; } finally { $('m-go').disabled = false; }
  };
}
