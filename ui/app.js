'use strict';
// SameSame demo UI. Plain JavaScript, no build step, no external requests.
const S = {vertical: 'sightseeing', city: null, q: '', days: 14, profile: 'balanced', view: 'after', sort: 'recommended',
           meta: null, pick: null, rv: '', pv: 'hotel'};
const app = document.getElementById('app');
const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const usd = x => '$' + Number(x).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const num = x => Number(x).toLocaleString('en-US');
const pct = (x, d = 1) => (100 * x).toFixed(d) + '%';
const plural = (n, w) => `${num(n)} ${w}${n === 1 ? '' : 's'}`;
const hue = s => { let h = 7; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) % 360; return h; };
const initials = n => n.replace(/[^A-Za-z0-9 ]/g, '').split(/\s+/).filter(w => !/^(the|of|at|and|by|a)$/i.test(w)).slice(0, 2).map(w => w[0]).join('').toUpperCase();
const thumb = (name, id) => `<div class="thumb" style="background:hsl(${hue(id)} 78% 89%);color:hsl(${hue(id)} 60% 24%)">${esc(initials(name))}</div>`;
const sup = s => `<span class="sup">${esc(s)}</span>`;
const DAYS = [[1, 'Tomorrow'], [3, 'In 3 days'], [14, 'In 2 weeks'], [60, 'In 2 months']];
const PROFILES = [['price_first', 'Price first'], ['balanced', 'Balanced'], ['flexible', 'Flexible']];
const BAR = {coverage: 'Reach', price: 'Price', flex: 'Flex', reliability: 'Trust', content: 'Content'};
const SLOT_VALUES = {
  hotel: {bed: ['king', 'queen', 'twin', 'double', 'single'], view: ['sea', 'city', 'garden', 'pool'], board: ['RO', 'BB', 'HB', 'FB', 'AI'],
          room_class: ['standard', 'superior', 'deluxe', 'premier', 'executive', 'club', 'family', 'junior_suite', 'suite']},
  sightseeing: {transfers: ['shared', 'private', 'none'], meal: ['dinner', 'lunch', 'none'], guide: ['live', 'audio', 'none'],
                access: ['fast_track', 'vip', 'general'], time: ['prime', 'any']}};
const NICE = {RO: 'room only', BB: 'breakfast', HB: 'half board', FB: 'full board', AI: 'all inclusive', fast_track: 'fast track', junior_suite: 'junior suite', room_class: 'room class'};
const nice = v => NICE[v] || String(v).replace(/_/g, ' ');

const WRITES = new Set(['teach', 'decide', 'undo']);
let writing = false;
async function api(path, body) {
  // A write is sent with a one-time key (a retry of the same request acts once), and a
  // second click while the first is still being saved is refused here.
  const write = WRITES.has(path);
  if (write && writing) throw new Error('the previous change is still being saved');
  const once = (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2);
  const opt = body ? {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Reviewer': 'demo-reviewer', 'Idempotency-Key': once}, body: JSON.stringify(body)} : {};
  if (write) { writing = true; document.body.classList.add('busy'); }
  try {
    const r = await fetch('api/' + path, opt);
    if (!r.ok) {
      let msg = r.statusText;
      try { const j = await r.json(); msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail); } catch (e) { /* keep status text */ }
      throw new Error(msg);
    }
    return await r.json();
  } finally {
    if (write) { writing = false; document.body.classList.remove('busy'); }
  }
}
function toast(html, ms = 6000) {
  const t = $('#toast');
  t.innerHTML = html; t.hidden = false;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => { t.hidden = true; }, ms);
}
const fail = e => `<div class="err">Something went wrong: ${esc(e.message)}. The catalogue is unchanged.</div>`;
function seg(name, options, value, cls = '') {
  return `<div class="seg ${cls}" data-seg="${name}">${options.map(([v, l]) => `<button data-v="${esc(v)}" class="${String(v) === String(value) ? 'on' : ''}">${esc(l)}</button>`).join('')}</div>`;
}
function bindSeg(root, onChange) {
  $$('[data-seg]', root).forEach(el => el.addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b) return;
    $$('button', el).forEach(x => x.classList.toggle('on', x === b));
    onChange(el.dataset.seg, b.dataset.v);
  }));
}
// A view that waited for the server must not draw over the page the user has moved to since.
const here = () => location.hash || '#/';
function setTab(name) { $$('#nav a').forEach(a => a.classList.toggle('on', a.dataset.tab === name)); window.scrollTo(0, 0); }
async function refreshMeta() {
  S.meta = await api('meta');
  const c = S.meta.counts;
  $('#nav-open').textContent = c.reviews_product + c.reviews_variant || '';
  $('#pill-ranker').textContent = S.meta.ranker === 'go' ? 'Ranker: Go' : 'Ranker: Python fallback';
  $('#pill-data').title = S.meta.data_note;
  if (!S.city) S.city = S.meta.cities[S.vertical][0];
}

// ---------------------------------------------------------------------------------- search
function controls() {
  const cities = S.meta.cities[S.vertical] || [];
  return `<div class="controls">
    <label class="field"><span>What</span>${seg('vertical', [['sightseeing', 'Sightseeing'], ['hotel', 'Hotels']], S.vertical)}</label>
    <label class="field"><span>Where</span><select id="city">${cities.map(c => `<option ${c === S.city ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select></label>
    <label class="field"><span>Search</span><input id="q" type="text" maxlength="80" placeholder="burj, cruise, atlantis…" value="${esc(S.q)}"></label>
    <label class="field"><span>Travel date</span>${seg('days', DAYS, S.days)}</label>
    <label class="field"><span>Buyer wants</span>${seg('profile', PROFILES, S.profile)}</label>
    <label class="field"><span>Order</span>${seg('sort', [['recommended', 'Recommended'], ['price', 'Price']], S.sort)}</label>
    <label class="field"><span>Show</span>${seg('view', [['before', 'Supplier feed'], ['after', 'SameSame']], S.view, 'hl')}</label>
  </div>`;
}
async function viewSearch() {
  setTab('search');
  app.innerHTML = `<h1 id="headline"></h1><p class="sub" id="subline"></p>${controls()}<div id="results"><div class="loading">Searching…</div></div>`;
  bindSeg(app, (name, v) => {
    S[name] = name === 'days' ? Number(v) : v;
    if (name === 'vertical') { S.city = S.meta.cities[v][0]; S.q = ''; return viewSearch(); }
    results();
  });
  $('#city').addEventListener('change', e => { S.city = e.target.value; results(); });
  let timer; $('#q').addEventListener('input', e => { S.q = e.target.value; clearTimeout(timer); timer = setTimeout(results, 220); });
  results();
}
let searchSeq = 0;
async function results() {
  const box = $('#results'); if (!box) return;
  const seq = ++searchSeq;                       // a slow earlier answer must not replace a newer one
  const qs = `vertical=${S.vertical}&city=${encodeURIComponent(S.city)}&q=${encodeURIComponent(S.q)}`;
  const before = S.view === 'before';
  $('#headline').innerHTML = before ? 'What suppliers <mark>send</mark>.' : '<mark>One card</mark> per product. One price per variant.';
  $('#subline').textContent = before
    ? 'Every row is one supplier listing, cheapest first. The same thing appears under many names, and different things under almost the same name.'
    : 'Listings that are the same product share a card. Inside it, offers are compared only when they deliver the same variant. Every position has a reason.';
  try {
    if (before) {
      const r = await api(`raw?${qs}&limit=120`);
      if (seq !== searchSeq) return;
      if (!r.total) { box.innerHTML = '<div class="empty"><b>No listings match</b>Try a shorter search.</div>'; return; }
      box.innerHTML = `<div class="frame"><div class="head"><h3>${plural(r.total, 'supplier listing')}</h3>
          <span class="pill grey">dot colour = the product SameSame will place the row in</span></div><div class="body"><table>
        <tr><th></th><th>Supplier</th><th>Title, as supplied</th><th>Option, as supplied</th><th class="num">Price</th><th class="num">USD</th><th>Cancellation, as supplied</th></tr>
        ${r.rows.map(x => `<tr><td><span class="dot" style="background:hsl(${hue(x.product)} 70% 52%)"></span></td><td>${sup(x.supplier)}</td>
          <td>${esc(x.title)}</td><td>${esc(x.option) || '<span class="m" style="color:var(--mute)">(none)</span>'}</td>
          <td class="num">${num(x.price)} ${esc(x.currency)}</td><td class="num">${usd(x.price_usd)}</td><td>${esc(x.cancel)}</td></tr>`).join('')}
        </table></div></div>${r.total > r.rows.length ? `<p class="note">Showing the first ${r.rows.length} of ${num(r.total)} rows.</p>` : ''}`;
      return;
    }
    const r = await api(`search?${qs}&days=${S.days}&profile=${S.profile}&sort=${S.sort}&limit=60`);
    if (seq !== searchSeq) return;
    const strip = `<div class="strip">
      <div><b>${num(r.listings)}</b><span>supplier offers in ${esc(S.city)}</span></div>
      <div><b>${num(r.products)}</b><span>products after matching</span></div>
      <div><b>${num(r.total)}</b><span>${r.total === 1 ? 'card' : 'cards'} for this search</span></div>
      <div class="now"><b>${r.ms} ms</b><span>ranked by the ${r.engine === 'go' ? 'Go' : 'Python'} ranker</span></div></div>`;
    if (!r.total) { box.innerHTML = strip + '<div class="empty"><b>No products match</b>Try a shorter search, or switch destination.</div>'; return; }
    box.innerHTML = strip + `<div class="grid">${r.cards.map(cardHTML).join('')}</div>`;
    $$('.card', box).forEach(el => el.addEventListener('click', () => { location.hash = '#/p/' + el.dataset.id; }));
  } catch (e) { if (seq === searchSeq) box.innerHTML = fail(e); }
}
function cardHTML(c, i) {
  const l = c.lead;
  return `<div class="card" data-id="${esc(c.id)}">${thumb(c.name, c.id)}
    <div><div class="rank">#${i + 1} · score ${c.score.toFixed(2)}</div><h3>${esc(c.name)}</h3>
      <div class="chips"><span class="pill p">${plural(c.suppliers, 'supplier')}</span><span class="pill v">${plural(c.variants, 'variant')}</span>
      <span class="pill o">${plural(c.offers, 'offer')}</span>${c.unverified ? `<span class="pill red">${c.unverified} in review</span>` : ''}</div></div>
    <div class="lead"><div class="price"><small>best offer</small>${usd(l.price_usd)}</div>
      <div class="what">${esc(l.label)}</div>
      <div class="why">Supplier ${esc(l.supplier)} · ${esc(l.reason)}${l.offers > 1 ? ` · best of ${l.offers}` : ''}</div>
      <div class="bars">${Object.keys(BAR).map(k => `<div><i style="--w:${Math.round(100 * c.why[k])}%"></i><span>${BAR[k]}</span></div>`).join('')}</div></div></div>`;
}

// --------------------------------------------------------------------------------- product
function highlight(text, evidence) {
  let html = esc(text);
  const phrases = Object.values(evidence || {}).map(e => e[0]).filter(p => p && /^[a-z0-9 +]+$/.test(p)).sort((a, b) => b.length - a.length);
  for (const ph of phrases) {
    const body = ph.split(' ').map(w => w.replace(/[+]/g, '\\+')).join('[^A-Za-z0-9<>]+');
    html = html.replace(new RegExp('(^|[^A-Za-z0-9>])(' + body + ')(?![A-Za-z0-9])', 'i'), (m, a, b) => `${a}<span class="ev">${b}</span>`);
  }
  return html;
}
function slotChips(v, vertical) {
  const order = vertical === 'hotel' ? ['room_class', 'bed', 'view', 'board', 'extra'] : ['level', 'access', 'time', 'day', 'duration', 'transfers', 'meal', 'guide'];
  const quiet = {transfers: 'none', meal: 'none', guide: 'none', access: 'general', time: 'any', day: 1, view: 'none', duration: '-'};
  const out = [];
  for (const k of order) {
    const val = v.slots[k];
    if (v.unknown.includes(k) || val === null) { out.push(`<span class="pill red">${nice(k)}: not stated</span>`); continue; }
    if (Array.isArray(val)) { if (val.length) out.push(`<span class="pill v">${nice(k)}: ${val.map(nice).join(', ')}</span>`); continue; }
    if (val === quiet[k] || val === undefined) continue;
    out.push(`<span class="pill v">${nice(k)}: ${esc(nice(val))}${k === 'duration' ? ' h' : ''}</span>`);
  }
  v.named.forEach(w => out.push(`<span class="pill o">named option: ${esc(w)}</span>`));
  v.unexplained.forEach(w => out.push(`<span class="pill red">unexplained: ${esc(w)}</span>`));
  return out.join('') || '<span class="pill grey">standard, nothing added</span>';
}
function window_(t, o) {
  if (t.flex) return t.window >= 48 ? `free for ${Math.round(t.window / 24)} more days` : `free for ${Math.round(t.window)} more hours`;
  return o.cancel_h === null ? 'non-refundable' : 'free window has closed';
}
function offerRows(v) {
  const row = (o, dom) => `<tr class="${dom ? 'dom' : o.rank === 1 ? 'lead-row' : ''}"><td class="num">${dom ? '—' : o.rank}</td><td>${sup(o.supplier)}</td>
    <td class="num"><b>${usd(o.price_usd)}</b></td><td>${window_(o.terms, o)}</td><td>${o.terms.pay_later ? 'pay later' : 'pay now'}${o.terms.avail ? '' : ' · on request'}</td>
    <td class="num">${pct(o.terms.rel)}</td><td class="num">${usd(o.effective_price)}</td>
    <td>${esc(o.reason)}${o.price_to_win !== null && o.price_to_win !== undefined ? ` <span style="color:var(--mute)">· would lead at ${usd(o.price_to_win)}</span>` : ''}</td></tr>`;
  return v.shown.map(o => row(o, false)).join('') + v.dominated.map(o => row(o, true)).join('');
}
const recRow = r => `<tr><td style="width:34px">${sup(r.supplier)}</td><td>${esc(r.title)}${r.flags.length ? ` <span class="pill o">${esc(r.flags.join(', ').replace(/_/g, ' '))}</span>` : ''}</td></tr>`;
async function viewProduct(id) {
  setTab('search');
  app.innerHTML = '<div class="loading">Opening the product…</div>';
  let d;
  const at = here();
  try { d = await api(`product/${encodeURIComponent(id)}?days=${S.days}&profile=${S.profile}`); } catch (e) { if (here() === at) app.innerHTML = `<a class="back" href="#/">← Back to search</a>${fail(e)}`; return; }
  if (here() !== at) return;
  const p = d.product, hotel = p.vertical === 'hotel';
  const srcOf = k => { const s = p.sources[k]; return s ? (Array.isArray(s) ? s.join(' ') : s) : '—'; };
  const verified = d.variants.filter(v => v.status === 'verified').length, open = d.variants.filter(v => v.status === 'unverified').length;
  app.innerHTML = `<a class="back" href="#/">← Back to search</a>
    <div class="phead">${thumb(p.name, p.id)}<div><h1>${esc(p.name)}</h1>
      <div class="chips"><span class="pill dark">${hotel ? 'Hotel' : 'Sightseeing'} · ${esc(p.city)}</span>${p.star ? `<span class="pill grey">${p.star}★</span>` : ''}
        <span class="pill p">${plural(p.suppliers.length, 'supplier')} · ${plural(p.records.length, 'record')}</span>
        <span class="pill v">${plural(d.variants.length, 'variant')} · ${verified} verified${open ? ` · ${open} in review` : ''}</span>
        <span class="pill o">content ${pct(p.fill_rate, 0)} filled (best single supplier ${pct(p.best_single_fill_rate, 0)})</span>
        <span class="pill grey">${p.images_before} photos → ${p.images_after} after de-duplication</span></div></div></div>
    <div class="controls" style="margin-top:16px"><label class="field"><span>Travel date</span>${seg('days', DAYS, S.days)}</label>
      <label class="field"><span>Buyer wants</span>${seg('profile', PROFILES, S.profile)}</label>
      <span class="pill grey" style="align-self:center">ranked by the ${d.engine === 'go' ? 'Go' : 'Python'} ranker</span></div>
    <div class="two">
      <div class="frame"><div class="head"><span class="badge bg-p">P</span><h3>Merged record</h3><span class="pill grey">best value per field, with its source</span></div>
        <div class="kv"><b>Name</b><span>${esc(p.name)}</span><span class="src">from ${esc(srcOf('name'))}</span>
          ${hotel ? `<b>Address</b><span>${esc(p.address || '—')}</span><span class="src">from ${esc(srcOf('address'))}</span><b>Stars</b><span>${p.star ?? '—'}</span><span class="src">from ${esc(srcOf('star'))}</span>` : ''}
          <b>Category</b><span>${esc(p.category || '—')}</span><span class="src">from ${esc(srcOf('category'))}</span>
          <b>Location</b><span class="mono">${p.lat !== null ? p.lat.toFixed(4) + ', ' + p.lon.toFixed(4) : 'not supplied'}</span><span class="src">median of ${esc(srcOf('geo'))}</span>
          <b>Description</b><span>${esc((p.description || '—').slice(0, 170))}</span><span class="src">from ${esc(srcOf('description'))}</span></div></div>
      <div class="frame"><div class="head"><h3>${plural(p.records.length, 'supplier record')} merged into this product</h3></div><div class="body">
        <table>${p.records.slice(0, 5).map(recRow).join('')}</table>
        ${p.records.length > 5 ? `<details><summary>Show the other ${p.records.length - 5}</summary><table>${p.records.slice(5).map(recRow).join('')}</table></details>` : ''}</div></div>
    </div>
    <div class="vhead"><h2>Variants <span style="font-weight:500;color:var(--mute);font-size:15px">· offers are ranked inside a variant, never across</span></h2>
      <button class="btn live" id="live" title="Simulates the suppliers answering one live search: prices move, some offers do not come back. The catalogue mapping is reused; only the ranking is recomputed.">Suppliers answer again · re-rank live</button></div>
    <div id="livebar"></div><div id="variants"></div>`;
  const draw = () => {
    $('#variants').innerHTML = d.variants.map(v => variantHTML(v, p.vertical, v.id === d.lead_variant)).join('');
    $$('[data-cmp]', app).forEach(b => b.addEventListener('click', e => { e.preventDefault(); pick(b.dataset.cmp); }));
  };
  draw();
  bindSeg(app, (name, v) => { S[name] = name === 'days' ? Number(v) : v; viewProduct(id); });
  $('#live').onclick = async () => {
    // One simulated live search: every offer comes back with a price up to 7% away from the
    // cached one, and about one in ten does not come back at all.
    const offers = []; let silent = 0;
    for (const v of d.variants) for (const o of [...v.shown, ...v.dominated]) {
      if (Math.random() < 0.1) { silent++; continue; }
      offers.push({supplier: o.supplier, id: o.id, price_usd: Math.round(o.price_usd * (0.93 + 0.14 * Math.random()) * 100) / 100,
                   cancel_h: o.cancel_h, pay_later: o.pay_later, available: o.available});
    }
    if (!offers.length) return;
    let r; try { r = await api('rank', {days: S.days, profile: S.profile, offers}); } catch (e) { toast(esc(e.message)); return; }
    if (here() !== at || !$('#livebar')) return;
    const got = {}; ((r.products[0] || {}).variants || []).forEach(v => { got[v.id] = v; });
    d.variants.forEach(v => { v.shown = got[v.id] ? got[v.id].shown : []; v.dominated = got[v.id] ? got[v.id].dominated : []; });
    d.lead_variant = (r.products[0] || {}).lead_variant || d.lead_variant;
    d.variants.sort((a, b) => (a.id !== d.lead_variant) - (b.id !== d.lead_variant) || (a.status === 'unverified') - (b.status === 'unverified') || (a.shown[0] ? a.shown[0].price_usd : 9e9) - (b.shown[0] ? b.shown[0].price_usd : 9e9));
    $('#livebar').innerHTML = `<div class="strip livestrip"><div class="now"><b>${r.ms} ms</b><span>to rank this live response (${r.engine === 'go' ? 'Go' : 'Python'} ranker)</span></div>
      <div><b>${num(offers.length)}</b><span>offers came back, with new prices</span></div>
      <div><b>${num(silent)}</b><span>offers did not come back</span></div>
      <div><b>0</b><span>listings re-matched: the mapping was ready</span></div></div>
      <p class="note">Simulated live response. Each offer was found in the catalogue by supplier id and option id, then ranked with the same rules.</p>`;
    draw();
  };
}
function variantHTML(v, vertical, lead) {
  const status = v.status === 'verified' ? `<span class="pill green">VERIFIED · ${v.suppliers.length} suppliers agree</span>`
    : v.status === 'unverified' ? '<span class="pill red">IN REVIEW · sold on its own until answered</span>' : '<span class="pill grey">SEPARATE · differs on a stated fact</span>';
  const pill = status + (lead ? '<span class="pill dark">ON THE CARD</span>' : '');
  return `<div class="frame variant"><div class="head"><span class="badge bg-v">V</span><h3>${esc(v.label)}</h3>${pill}
      <span style="margin-left:auto">${v.suppliers.map(sup).join(' ')}</span></div>
    <div class="slots">${slotChips(v, vertical)}</div>
    <div class="body">${v.shown.length + v.dominated.length ? `<table><tr><th class="num">#</th><th>Supplier</th><th class="num">Price</th><th>Cancellation on this date</th><th>Payment</th><th class="num">Confirms</th><th class="num">Effective</th><th>Why it is here</th></tr>${offerRows(v)}</table>`
      : '<p class="note" style="padding:6px 4px">No supplier returned this variant for this search.</p>'}</div>
    <details><summary>${plural(v.members.length, 'listing')} behind this variant, with the words that prove each fact</summary>
      ${v.members.map(m => `<div class="listing">${sup(m.supplier)}<div><div class="t">${highlight(m.title, m.evidence)}${m.option ? ' · ' + highlight(m.option, m.evidence) : ''}</div>
        <div class="m">${m.inclusions ? 'Includes: ' + highlight(m.inclusions.join(', '), m.evidence) : m.meal ? 'Meal field: ' + highlight(String(m.meal).replace(/_/g, ' '), m.evidence) : esc(m.description.slice(0, 160))}
        ${m.fixes.length ? ` · spelling fixed: ${m.fixes.map(f => esc(f[0] + ' → ' + f[1])).join(', ')}` : ''}${m.how !== 'verified' && m.how !== 'own' ? ` · <b>${esc(m.how)}</b>` : ''}</div></div>
        <div style="text-align:right"><div class="mono">${num(m.price)} ${esc(m.currency)}</div><a href="#" class="linkish" data-cmp="${esc(m.key)}">compare</a></div></div>`).join('')}
    </details></div>`;
}
function pick(key) {
  if (!S.pick || S.pick === key) { S.pick = key; toast(`Picked <b>${esc(key)}</b>. Now pick a second listing to see why they are the same or different.`, 9000); return; }
  const a = S.pick; S.pick = null; $('#toast').hidden = true; openWhy(a, key);
}

// ------------------------------------------------------------------------------------- why
function sideHTML(x) {
  return `<div class="side"><div style="display:flex;gap:10px;align-items:center;margin-bottom:6px">${sup(x.supplier)}<b style="color:var(--ink)">${highlight(x.title, x.evidence)}</b></div>
    ${x.option ? `<div>${highlight(x.option, x.evidence)}</div>` : ''}
    <div class="m" style="color:var(--mute);font-size:13px">${x.inclusions ? 'Includes: ' + highlight(x.inclusions.join(', '), x.evidence) : x.meal ? 'Meal field: ' + esc(x.meal) : esc(x.description.slice(0, 140))}</div>
    <div class="mono" style="margin-top:6px">${num(x.price)} ${esc(x.currency)} = ${usd(x.price_usd)} · ${x.cancel_h === null ? 'non-refundable' : 'free cancellation until ' + x.cancel_h + ' h before'}</div></div>`;
}
async function openWhy(a, b) {
  const sheet = $('#sheet'); $('#modal').hidden = false; sheet.innerHTML = '<div class="loading">Comparing…</div>';
  let d; try { d = await api(`why?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`); } catch (e) { sheet.innerHTML = fail(e) + '<p><button class="btn" id="close">Close</button></p>'; $('#close').onclick = () => { $('#modal').hidden = true; }; return; }
  const verdict = d.same_variant ? 'Same product, same variant. <mark>Prices are compared.</mark>' : d.same_product ? 'Same product, <mark>different variant</mark>. Never price-compared.' : '<mark>Different products.</mark>';
  const P = d.p, V = d.v;
  let pHTML = '<div class="big">Not in the same destination</div>';
  if (P && P.same_record) pHTML = '<div class="big">Same supplier record</div><p class="note">Both options belong to one product code of one supplier.</p>';
  else if (P) pHTML = `<div class="big">${pct(P.probability, 0)} likely the same product</div>
      <div class="gauge"><i style="--w:${Math.round(100 * P.score)}%"></i><u style="left:${100 * P.review_from}%">review from</u><u style="left:${100 * P.merge_at}%">merge at</u></div>
      <table>${P.features.map(f => `<tr><td>${esc(f.name)}</td><td class="num">${f.value}</td></tr>`).join('')}</table>`;
  const fmt = x => Array.isArray(x) ? (x.length ? x.join(', ') : '—') : x === null ? 'not stated' : esc(nice(x));
  const vText = {same: 'Every stated fact agrees', diff: 'A stated fact differs', unsure: 'Cannot be proven either way'};
  const diffPrice = Math.abs(d.a.price_usd - d.b.price_usd);
  sheet.innerHTML = `<div style="display:flex;align-items:start;gap:16px"><h1 style="font-size:32px;flex:1">${verdict}</h1><button class="btn" id="close">Close</button></div>
    <div class="sides">${sideHTML(d.a)}${sideHTML(d.b)}</div>
    <div class="tiers">
      <div class="tier" style="background:var(--p-soft)"><h3><span class="badge bg-p">P</span>Product · judged by probability</h3>${pHTML}</div>
      <div class="tier" style="background:var(--v-soft)"><h3><span class="badge bg-v">V</span>Variant · judged by logic</h3>
        ${V ? `<div class="big">${d.same_variant && V.verdict !== 'same' ? 'Linked by a reviewer' : vText[V.verdict]}</div><table>${V.rows.filter(r => r.answer !== 'same' || (r.a !== 'none' && r.a !== 'any' && r.a !== 'general' && r.a !== '-' && r.a !== 1 && !(Array.isArray(r.a) && !r.a.length)))
          .map(r => `<tr><td>${esc(nice(r.slot))}</td><td>${fmt(r.a)}</td><td>${fmt(r.b)}</td><td><span class="ans ${r.answer}">${r.answer === 'diff' ? 'differs' : r.answer}</span></td></tr>`).join('') || '<tr><td>All slots at their default on both sides</td></tr>'}</table>` : '<div class="big">—</div>'}</div>
      <div class="tier" style="background:var(--o-soft)"><h3><span class="badge bg-o">O</span>Offer · judged by arithmetic</h3>
        <div class="big">${d.same_variant ? usd(diffPrice) + ' apart for the same thing' : 'Not comparable'}</div>
        <table><tr><td>Price</td><td class="num">${usd(d.a.price_usd)}</td><td class="num">${usd(d.b.price_usd)}</td></tr>
        <tr><td>Free cancellation</td><td class="num">${d.a.cancel_h === null ? 'no' : d.a.cancel_h + ' h'}</td><td class="num">${d.b.cancel_h === null ? 'no' : d.b.cancel_h + ' h'}</td></tr></table>
        <p class="note">${d.same_variant ? 'Because the variant is the same, the dearer offer has to earn its place with better terms or it is dropped as dominated.' : 'A lower price for a different variant is not a better price. These two are never ranked against each other.'}</p></div>
    </div>`;
  $('#close').onclick = () => { $('#modal').hidden = true; };
}
$('#modal').addEventListener('click', e => { if (e.target.id === 'modal') $('#modal').hidden = true; });

// ---------------------------------------------------------------------------------- review
async function undoLast() {
  try {
    const u = await api('undo', {});
    toast(u.undone ? `Undone. The decision stays in the audit log, switched off. ${num(u.reviews_after)} questions open.` : 'Nothing to undo: no reviewer decision is in force.');
  } catch (e) { toast('Not undone: ' + esc(e.message)); }
  await refreshMeta(); if (here() === '#/review') viewReview();
}
async function act(promise, label) {
  try {
    const r = await promise;
    const cleared = r.cleared ?? 0;
    toast(`${label}: cleared <b>${num(Math.max(cleared, 0))}</b> ${cleared === 1 ? 'question' : 'questions'}${r.seconds !== undefined ? ` in ${r.seconds} s` : ''}${r.listings_reread ? `, re-read ${num(r.listings_reread)} listings` : ''}. <button class="btn sm" id="undo">Undo</button>`, 9000);
    $('#undo').onclick = undoLast;
  } catch (e) { toast('Not saved: ' + esc(e.message)); }
  await refreshMeta(); if (here() === '#/review') viewReview();
}
function meansForm(vertical, phrase) {
  const slots = SLOT_VALUES[vertical];
  return `<select data-slot>${Object.keys(slots).map(s => `<option value="${s}">${nice(s)}</option>`).join('')}</select>
    <select data-value>${slots[Object.keys(slots)[0]].map(v => `<option value="${v}">${nice(v)}</option>`).join('')}</select>
    <button class="btn sm dark" data-save>Save</button>`;
}
async function viewReview() {
  setTab('review');
  if (!$('#rv-root')) app.innerHTML = '<div class="loading">Loading the review desk…</div>';
  let d; try { d = await api(`review?limit=24${S.rv ? '&vertical=' + S.rv : ''}`); } catch (e) { if (here() === '#/review') app.innerHTML = fail(e); return; }
  if (here() !== '#/review') return;
  const phrase = x => `<div class="rule" data-vertical="${x.vertical}" data-phrase="${esc(x.phrase)}">
      <div class="rl"><span class="ph">${esc(x.phrase)}</span><span class="pill ${x.vertical === 'hotel' ? 'p' : 'v'}">${x.vertical === 'hotel' ? 'hotels' : 'sightseeing'}</span><b>blocks ${num(x.blocks)}</b></div>
      <div class="acts">${x.suggestion ? `<button class="btn sm hl" data-do="slot" data-slot="${x.suggestion.slot}" data-value="${x.suggestion.value}">Means ${nice(x.suggestion.slot)}: ${nice(x.suggestion.value)}</button>` : ''}
        <button class="btn sm" data-do="means">It means…</button><button class="btn sm" data-do="ignore">No meaning, ignore</button><button class="btn sm" data-do="distinct">Names a separate option</button></div>
      <div class="ex">e.g. ${esc(x.example)}</div><div class="ex form" hidden></div></div>`;
  const habit = x => `<div class="rule" data-vertical="${x.vertical}" data-supplier="${esc(x.supplier)}" data-slot="${x.slot}">
      <div class="rl">${sup(x.supplier)}<span>says nothing about <b>${nice(x.slot)}</b> on <b>${num(x.blocks)}</b> options in review</span></div>
      <div class="acts"><span style="font-weight:600">Silence means</span><select data-value>${(SLOT_VALUES[x.vertical][x.slot] || []).map(v => `<option value="${v}">${nice(v)}</option>`).join('')}</select>
        <button class="btn sm dark" data-do="habit">Set rule</button></div></div>`;
  const item = x => x.kind === 'product'
    ? `<div class="item" data-id="${x.id}"><div class="chips"><span class="pill p">same product?</span><span class="pill grey">${esc(x.city)} · model says ${pct(x.p, 0)}</span></div>
        ${x.sides.map(s => `<div style="margin-top:7px">${sup(s.supplier)} <b style="color:var(--ink)">${esc(s.title)}</b> <span style="color:var(--mute)">· ${plural(s.options, 'option')}</span></div>`).join('')}
        <div class="cands"><button class="btn sm dark" data-ans="same">Same product</button><button class="btn sm" data-ans="different">Different products</button>
          <a href="#" class="linkish" data-why="${esc(x.sides[0].key)}|||${esc(x.sides[1].key)}">see the evidence</a></div></div>`
    : `<div class="item" data-id="${x.id}"><div class="chips"><span class="pill v">same variant?</span><span class="pill o">hides a ${usd(x.stake_usd)} price gap</span>
          ${x.unknown.map(u => `<span class="pill red">${nice(u)}: not stated</span>`).join('')}${x.runs.map(u => `<span class="pill red">unexplained: ${esc(u)}</span>`).join('')}</div>
        <div style="margin-top:7px">${sup(x.listing.supplier)} <b style="color:var(--ink)">${esc(x.listing.title)}</b>${x.listing.option ? ' · ' + esc(x.listing.option) : ''} <span class="mono" style="color:var(--mute)">${usd(x.listing.price_usd)}</span></div>
        <div class="cands">${x.candidates.slice(0, 4).map(c => `<button class="btn sm ${x.suggest === c.key ? 'hl' : ''}" data-ans="same" data-as="${esc(c.key)}">Same as: ${esc(c.label)} · ${usd(c.best_price)}</button>`).join('')}
          <button class="btn sm dark" data-ans="different">None of these</button></div></div>`;
  app.innerHTML = `<div id="rv-root"><h1><mark>${num(d.open)}</mark> open questions.</h1>
    <p class="sub">Nothing here was guessed. Each listing below is still on sale, on its own, until someone answers. Together they hide ${usd(d.stake_usd)} of price differences. Explain a phrase or a supplier habit once, and every listing that uses it is re-read.</p>
    <div class="controls">${seg('rv', [['', 'Everything'], ['hotel', 'Hotels'], ['sightseeing', 'Sightseeing']], S.rv)}
      <span class="pill grey" style="align-self:center">${num(d.by_kind.variant || 0)} variant · ${num(d.by_kind.product || 0)} product</span>
      <button class="btn" id="rv-undo" style="margin-left:auto;align-self:center" ${S.meta.store.decision ? '' : 'disabled'} title="Switches off the most recent reviewer action and rebuilds. The receipt stays.">Undo last decision</button></div>
    ${d.open ? `<div class="cols"><div>
      <div class="frame"><div class="head"><span class="badge bg-v">1</span><h3>Teach a phrase once</h3><span class="pill grey">most blocking first</span></div><div>${d.phrases.slice(0, 9).map(phrase).join('') || '<div class="empty">No unexplained phrases left.</div>'}</div></div>
      <div class="frame" style="margin-top:18px"><div class="head"><span class="badge bg-p">2</span><h3>State a supplier habit</h3></div><div>${d.habits.slice(0, 5).map(habit).join('') || '<div class="empty">No habits to state.</div>'}</div></div></div>
      <div class="frame"><div class="head"><span class="badge bg-o">3</span><h3>Answer one by one</h3><span class="pill grey">biggest hidden price gap first</span></div><div>${d.items.map(item).join('')}</div></div></div>`
      : '<div class="empty"><b>The queue is empty</b>Every option is verified, separate, or decided by a person.</div>'}</div>`;
  bindSeg(app, (name, v) => { S.rv = v; viewReview(); });
  $('#rv-undo').onclick = undoLast;
  $$('.rule[data-phrase]').forEach(row => {
    const vertical = row.dataset.vertical, ph = row.dataset.phrase, form = $('.form', row);
    $$('[data-do]', row).forEach(b => b.addEventListener('click', () => {
      const kind = b.dataset.do;
      if (kind === 'means') {
        form.hidden = false; form.innerHTML = `“${esc(ph)}” means ` + meansForm(vertical, ph);
        const sl = $('[data-slot]', form), va = $('[data-value]', form);
        sl.onchange = () => { va.innerHTML = SLOT_VALUES[vertical][sl.value].map(v => `<option value="${v}">${nice(v)}</option>`).join(''); };
        $('[data-save]', form).onclick = () => act(api('teach', {vertical, phrase: ph, kind: 'slot', slot: sl.value, value: va.value}), `“${esc(ph)}” = ${nice(va.value)}`);
      } else if (kind === 'slot') act(api('teach', {vertical, phrase: ph, kind: 'slot', slot: b.dataset.slot, value: b.dataset.value}), `“${esc(ph)}” = ${nice(b.dataset.value)}`);
      else act(api('teach', {vertical, phrase: ph, kind}), kind === 'ignore' ? `“${esc(ph)}” ignored` : `“${esc(ph)}” is a separate option`);
    }));
  });
  $$('.rule[data-supplier]').forEach(row => $('[data-do]', row).addEventListener('click', () => {
    const value = $('[data-value]', row).value;
    act(api('teach', {vertical: row.dataset.vertical, phrase: row.dataset.supplier, kind: 'convention', slot: row.dataset.slot, value}),
        `Supplier ${esc(row.dataset.supplier)}: no ${nice(row.dataset.slot)} stated = ${nice(value)}`);
  }));
  $$('.item').forEach(el => {
    $$('[data-ans]', el).forEach(b => b.addEventListener('click', () =>
      act(api('decide', {review_id: el.dataset.id, answer: b.dataset.ans, same_as: b.dataset.as || null}), b.dataset.ans === 'same' ? 'Linked' : 'Kept apart')));
    $$('[data-why]', el).forEach(a => a.addEventListener('click', e => { e.preventDefault(); const [x, y] = a.dataset.why.split('|||'); openWhy(x, y); }));
  });
}

// ----------------------------------------------------------------------------------- proof
const hb = (label, value, max, text, color) => `<div class="hb"><span>${label}</span><i style="--w:${Math.max(1.5, 100 * value / max)}%;--c:${color || 'var(--ink)'}"></i><b>${text}</b></div>`;
function curveSVG(rows) {
  const W = 620, H = 230, L = 46, B = 34, xs = rows.map(r => Math.log10(r.answers + 1)), mx = Math.max(...xs) || 1;
  const X = v => L + (W - L - 14) * v / mx, Y = v => 12 + (H - B - 12) * (1 - v);
  const line = rows.map((r, i) => `${X(xs[i]).toFixed(1)},${Y(r.recall).toFixed(1)}`).join(' ');
  return `<svg viewBox="0 0 ${W} ${H}" width="100%">
    ${[0, .25, .5, .75, 1].map(g => `<line x1="${L}" x2="${W - 14}" y1="${Y(g)}" y2="${Y(g)}" stroke="#E3E5EA"/><text x="${L - 8}" y="${Y(g) + 4}" font-size="11" text-anchor="end" fill="#676D79">${100 * g}%</text>`).join('')}
    <polyline points="${line}" fill="none" stroke="#0F766E" stroke-width="4" stroke-linejoin="round"/>
    ${rows.map((r, i) => `<circle cx="${X(xs[i])}" cy="${Y(r.recall)}" r="${r.stage === 'item by item' ? 4 : 6}" fill="${r.stage === 'item by item' ? '#fff' : '#0F766E'}" stroke="#0F766E" stroke-width="3"/>
      ${i === 0 || i === rows.length - 1 || r.stage !== rows[Math.min(i + 1, rows.length - 1)].stage ? `<text x="${X(xs[i]) + (i === 0 ? -4 : 6)}" y="${Y(r.recall) - 15}" font-size="11.5" font-weight="700" text-anchor="${i === 0 ? 'start' : 'end'}" fill="#0D0F14" stroke="#fff" stroke-width="4" paint-order="stroke">${pct(r.recall, 0)} · ${num(r.answers)} ${r.answers === 1 ? 'answer' : 'answers'}</text>` : ''}`).join('')}
    <text x="${(W + L) / 2}" y="${H - 6}" font-size="11.5" text-anchor="middle" fill="#676D79">reviewer answers (log scale): filled = one rule each, hollow = one item each</text></svg>`;
}
async function viewProof() {
  setTab('proof');
  app.innerHTML = '<div class="loading">Loading measured results…</div>';
  let m; try { m = await api('metrics'); } catch (e) { if (here() === '#/proof') app.innerHTML = fail(e); return; }
  if (here() !== '#/proof') return;
  if (m.missing) { app.innerHTML = '<div class="empty"><b>No benchmark results yet</b>Run <span class="mono">python scripts/benchmark.py</span> and reload.</div>'; return; }
  const v = S.pv, ss = m.samesame[v], bl = m.baselines[v], bv = m.buyer_view[v], of = m.offers[v].balanced, co = m.content[v], te = m.terms[v];
  const cur = m.review.curve[v], rules = cur.filter(r => r.stage !== 'item by item').slice(-1)[0], done = cur[cur.length - 1];
  const fm = ss.false_merges, perf = m.performance, on = (m.online || {}).places || [];
  const place = on.filter(p => p.place.startsWith(v)).sort((a, b) => b.offers - a.offers)[0] || null;   // the largest destination measured
  const rd = m.real_data;
  app.innerHTML = `<h1>Measured, <mark>not promised</mark>.</h1>
    <p class="sub">${esc(m.data)} ${esc(m.protocol)} ${num(m.test_set.listings)} listings from ${m.test_set.suppliers} suppliers in ${m.test_set.cities.join(', ')}. Reproduce with <span class="mono">python scripts/benchmark.py</span>.</p>
    <div class="controls">${seg('pv', [['hotel', 'Hotels'], ['sightseeing', 'Sightseeing']], v)}<span class="pill grey" style="align-self:center">${num(ss.options)} options · ${num(ss.products)} products · run ${esc(m.generated_at)}</span></div>
    <div class="tiles">
      <div class="tile hl"><b>${pct(ss.variant.false_merge_rate, 2)}</b><span>of auto-matched pairs are wrong</span><em>best fuzzy baseline: ${pct(bl.two_stage.variant.false_merge_rate)}</em></div>
      <div class="tile"><b>${pct(bv.samesame.wrong_item_rate, 1)}</b><span>of searches priced against the wrong item</span><em>best fuzzy baseline: ${pct(bv.two_stage.wrong_item_rate)}</em></div>
      <div class="tile"><b>${pct(bv.samesame.best_price_rate)}</b><span>of searches see the true best price, with no human input</span><em>baseline ${pct(bv.two_stage.best_price_rate)} · after review ${pct(m.review.buyer_view_after_review[v].best_price_rate)}</em></div>
      <div class="tile dark"><b>${place ? place.p95_ms.toFixed(1) + ' ms' : num(Math.round(perf.listings / perf.wall_seconds))}</b><span>${place ? `p95 to rank a whole city: ${num(place.offers)} offers, in Go` : 'listings matched per second'}</span><em>${num(Math.round(perf.listings / perf.wall_seconds))} listings/s matched offline, one process</em></div>
    </div>
    <div class="two" style="margin-top:18px">
      <div class="box"><h3>Can two offers be compared? Pairs from different suppliers</h3>
        ${[['Fuzzy text + distance', bl.fuzzy_geo.variant], ['TF-IDF + distance', bl.tfidf_geo.variant], ['Two-stage fuzzy, tuned', bl.two_stage.variant], ['SameSame, automatic', ss.variant], [`SameSame + ${rules.answers} rules`, rules], [`SameSame, queue answered`, done]]
          .map(([n, x], i) => `<div style="margin-top:10px;font-weight:700;color:var(--ink)">${n}</div>${hb('precision', x.precision, 1, pct(x.precision), i > 2 ? 'var(--v)' : '#9aa0aa')}${hb('recall', x.recall, 1, pct(x.recall), i > 2 ? 'var(--p)' : '#c3c7cf')}`).join('')}
        <p class="note">Precision: of the pairs a system calls the same, the share that truly are. Recall: of the truly-same pairs, the share it finds. Baselines are tuned on the training cities for their best F1. ${fm.false_merge_pairs ? `Of SameSame's ${num(fm.false_merge_pairs)} wrong pairs, ${num(fm.caused_by_omitted_fact)} come from listings where the supplier had dropped the one word that told them apart.` : 'SameSame made no wrong pair here.'}</p></div>
      <div class="box"><h3>Recall grows as the reviewer answers</h3>${curveSVG(cur)}
        <p class="note">${esc(m.review.note)} Automatic review rate ${pct(ss.review_rate)} of options; after ${rules.answers} rules ${pct(rules.review_rate)}, with precision at ${pct(rules.precision)}.
          ${(fa => fa.false_merge_pairs ? `With the whole queue answered precision is ${pct(done.precision)}: of the ${num(fa.false_merge_pairs)} wrong pairs, ${num(fa.caused_by_omitted_fact)} sit in groups where a supplier dropped the distinguishing word${fa.caused_by_identical_twin !== undefined ? ` and ${num(fa.caused_by_identical_twin)} where one supplier lists two different things with identical wording` : ''}.` : '')(m.review.after_review[v].false_merges)}</p></div>
    </div>
    <div class="two" style="margin-top:18px">
      <div class="box"><h3>What the buyer sees</h3>
        ${[['No matching', bv.no_matching], ['Fuzzy text + distance', bv.fuzzy_geo], ['Two-stage fuzzy', bv.two_stage], ['SameSame', bv.samesame]].map(([n, x], i) =>
          `<div style="margin-top:10px;font-weight:700;color:var(--ink)">${n}</div>${hb('price is for the wrong item', x.wrong_item_rate, 0.5, pct(x.wrong_item_rate), 'var(--red)')}${hb('sees the true best price', x.best_price_rate, 1, pct(x.best_price_rate), i === 3 ? 'var(--v)' : '#9aa0aa')}`).join('')}
        <p class="note">${num(bv.samesame.searches)} searches. Each lands on a listing whose variant at least two suppliers sell; the platform shows the cheapest offer in that listing's group.</p></div>
      <div class="box"><h3>Inside a variant: cheapest-first versus ranked (balanced buyer)</h3>
        ${hb('offers dropped as dominated', of.dominated_share, 0.5, pct(of.dominated_share), 'var(--o)')}
        ${hb('expected failed bookings, cheapest-first', of.expected_failure_cheapest_first, 0.08, pct(of.expected_failure_cheapest_first, 2), '#9aa0aa')}
        ${hb('expected failed bookings, ranked', of.expected_failure_ranked, 0.08, pct(of.expected_failure_ranked, 2), 'var(--v)')}
        ${hb('lead has free cancellation, cheapest-first', of.free_cancellation_cheapest_first, 1, pct(of.free_cancellation_cheapest_first, 0), '#9aa0aa')}
        ${hb('lead has free cancellation, ranked', of.free_cancellation_ranked, 1, pct(of.free_cancellation_ranked, 0), 'var(--v)')}
        ${hb('price paid for that, on average', of.price_premium_of_ranked_lead, 0.1, '+' + pct(of.price_premium_of_ranked_lead), 'var(--o)')}
        <p class="note">${num(of.comparisons)} comparisons across three travel dates. The price-first profile costs +${pct(m.offers[v].price_first.price_premium_of_ranked_lead)} and cuts expected failures to ${pct(m.offers[v].price_first.expected_failure_ranked, 2)}. Failure rates per supplier are hidden from the ranker, which only sees past confirmed and failed bookings.</p></div>
    </div>
    <div class="tiles" style="margin-top:18px">
      <div class="tile"><b>${pct(co.fill_rate_merged, 0)}</b><span>attributes filled on the merged record</span><em>best single supplier: ${pct(co.fill_rate_best_single_supplier, 0)}</em></div>
      <div class="tile"><b>${num(co.images_before)} → ${num(co.images_after)}</b><span>photos after de-duplication</span><em>synthetic photos; precision ${pct(co.image_dedup_precision, 0)}, recall ${pct(co.image_dedup_recall, 0)}</em></div>
      <div class="tile"><b>${pct(te.cancellation_read_correctly)}</b><span>cancellation rules read correctly from text</span><em>the other ${pct(te.flagged_not_understood)} are flagged and treated as non-refundable</em></div>
      <div class="tile"><b>${pct(m.blocking[v].pairs_avoided, 0)}</b><span>of pair comparisons avoided by blocking</span><em>${pct(m.blocking[v].blocking_recall, 2)} of true pairs still reached</em></div>
    </div>
    ${m.scale ? `<div class="two" style="margin-top:18px"><div class="box"><h3>Offline job: cold build, one process, 2 CPUs</h3><table><tr><th class="num">Listings</th><th class="num">Seconds</th><th class="num">Listings / s</th><th class="num">Peak memory</th><th class="num">Pairs per record</th></tr>
        ${m.scale.map(s => `<tr><td class="num">${num(s.listings)}</td><td class="num">${s.wall_seconds}</td><td class="num">${num(Math.round(s.listings / s.wall_seconds))}</td><td class="num">${s.peak_rss_mb == null ? 'n/a' : s.peak_rss_mb + ' MB'}</td><td class="num">${s.blocking.hotel.pairs_per_record.toFixed(0)} / ${s.blocking.sightseeing.pairs_per_record.toFixed(0)}</td></tr>`).join('')}</table>
        <p class="note">Destinations are independent, so the job splits across machines by city${perf.largest_destination_seconds ? `: the slowest of the ${perf.destinations} here (${esc(perf.largest_destination)}) took ${perf.largest_destination_seconds} s of the ${perf.all_destinations_seconds} s` : ''}. Pairs per record: hotels / sightseeing.</p></div>
      <div class="box"><h3>When feeds get messier</h3><table><tr><th>Feed errors</th><th class="num">SameSame precision</th><th class="num">recall</th><th class="num">in review</th><th class="num">Baseline precision</th><th class="num">recall</th></tr>
        ${m.robustness.map(r => `<tr><td><b>${r.messiness}×</b></td><td class="num">${pct(r[v].samesame.precision)}</td><td class="num">${pct(r[v].samesame.recall)}</td><td class="num">${pct(r[v].review_rate)}</td><td class="num">${pct(r[v].two_stage_baseline.precision)}</td><td class="num">${pct(r[v].two_stage_baseline.recall)}</td></tr>`).join('')}</table>
        <p class="note">Feed errors: the rates of thin listings, unknown wording and typos, as a multiple of the standard feeds. Model and baseline settings are not re-tuned. Messier feeds cost SameSame recall and review time, not precision.</p></div></div>` : ''}
    ${rd && rd.budgets ? `<h2>Outside the simulator</h2><div class="box"><h3>Product tier on a real public dataset: ${num(rd.records)} restaurant listings from two guides</h3>
      <table><tr><th>Promise asked for</th><th class="num">Clean labelled matches needed</th><th class="num">Labelled matches available</th><th>What happened on ${rd.test_pairs} unseen pairs (${rd.test_matches} true matches)</th></tr>
      ${rd.budgets.map(x => `<tr><td>at most ${pct(x.false_merge_budget, 0)} wrong merges, 95% confidence</td><td class="num">${x.clean_matches_needed_to_certify}</td><td class="num">${rd.train_matches}</td>
        <td>${x.certified ? `merged <b>${x.auto_merge.merged}</b> automatically, ${x.auto_merge.correct} correct · ${x.sent_to_review} sent to review, ${x.matches_sent_to_review} of them true matches` : `<b>declined to automate</b> · ${x.sent_to_review} pairs sent to review, ${x.matches_sent_to_review} of them true matches`}</td></tr>`).join('')}
      <tr><td>no promise: plain 0.5 cut-off</td><td class="num">—</td><td class="num">${rd.train_matches}</td><td>merged <b>${rd['plain_threshold_0.5'].merged}</b>, ${rd['plain_threshold_0.5'].correct} correct · F1 ${rd['plain_threshold_0.5'].f1.toFixed(3)}</td></tr></table>
      <p class="note">${esc(rd.source)}. Fields used: ${rd.fields_used.join(', ')}. The same features separate real names and addresses well. What the small label set cannot do is prove a tight error budget, and when the budget cannot be proven SameSame asks instead of merging. This is how it would behave on day one with a new vertical. A small and comparatively easy benchmark: evidence that the product tier is not tied to the simulator, not a claim of state of the art.</p></div>` : ''}
    <h2>Loss calculator</h2>
    <div class="box"><p class="sub" style="margin-bottom:14px">The rates are measured above, on simulated feeds. The volumes and unit costs are <b>examples</b>: replace them with your own.</p>
      <div class="calc">
        <label class="field"><span>Bookings per month</span><input type="number" id="c-n" value="100000" min="0"></label>
        <label class="field"><span>Average booking value, USD</span><input type="number" id="c-abv" value="${v === 'hotel' ? 260 : 60}" min="0"></label>
        <label class="field"><span>Cost of one wrong-item booking</span><input type="number" id="c-wrong" value="45" min="0"></label>
        <label class="field"><span>Cost of one failed booking</span><input type="number" id="c-fail" value="30" min="0"></label>
        <label class="field"><span>Wrong-item displays that end in a claim, %</span><input type="number" id="c-claim" value="5" min="0" max="100"></label>
        <label class="field"><span>Bookings lost per 1% overpay, %</span><input type="number" id="c-elastic" value="1" min="0" max="20"></label>
        <label class="field"><span>Margin, % of booking value</span><input type="number" id="c-margin" value="8" min="0" max="100"></label>
      </div><div id="calc-out"></div></div>
    <p class="note" style="margin-top:22px">Thresholds in use: ${Object.entries(m.model).map(([k, x]) => `${k}: merge at ${x.t_high.toFixed(3)}, review from ${x.t_low.toFixed(3)}, set on ${num(x.labelled_pairs)} cross-fitted labelled pairs for a ${pct(x.merge_budget, 0)} false-merge budget`).join(' · ')}.</p>`;
  bindSeg(app, (name, val) => { S.pv = val; viewProof(); });
  const calc = () => {
    const g = id => Number($('#' + id).value) || 0, n = g('c-n'), abv = g('c-abv'), claim = g('c-claim') / 100, el = g('c-elastic'), mg = g('c-margin') / 100;
    const row = (x, failRate) => {
      const wrong = n * x.wrong_item_rate * claim * g('c-wrong'), lost = n * Math.min(1, x.mean_overpay_when_right * 100 * el / 100) * abv * mg, failed = n * failRate * g('c-fail');
      return [wrong, lost, failed, wrong + lost + failed];
    };
    const a = row(bv.two_stage, of.expected_failure_cheapest_first), b = row(bv.samesame, of.expected_failure_ranked);
    const usd0 = y => '$' + num(Math.round(y));
    const tr = (name, x) => `<tr><td><b>${name}</b></td>${x.map(y => `<td class="num">${usd0(y)}</td>`).join('')}</tr>`;
    $('#calc-out').innerHTML = `<table><tr><th></th><th class="num">Wrong-item claims</th><th class="num">Margin lost to overpricing</th><th class="num">Failed bookings</th><th class="num">Per month</th></tr>
      ${tr('Fuzzy baseline, cheapest-first', a)}${tr('SameSame, ranked', b)}</table>
      <div class="tiles" style="margin-top:14px;grid-template-columns:1fr 2fr"><div class="tile hl"><b>${usd0(a[3] - b[3])}</b><span>less loss per month, under these example inputs</span></div>
      <div class="tile"><span>Wrong-item claims = bookings × wrong-item rate × claim share × cost. Margin lost = bookings × (overpay × elasticity) × booking value × margin. Failed = bookings × expected failure rate × cost. A model with stated inputs, not a forecast.</span></div></div>`;
  };
  $$('.calc input').forEach(i => i.addEventListener('input', calc)); calc();
}

// ----------------------------------------------------------------------------------- audit
async function viewAudit() {
  setTab('audit');
  app.innerHTML = '<div class="loading">Reading the audit log…</div>';
  let d, st; try { d = await api('audit?limit=120'); st = S.meta.store; } catch (e) { if (here() === '#/audit') app.innerHTML = fail(e); return; }
  if (here() !== '#/audit') return;
  const short = x => Object.entries(x).filter(([k]) => !['payload', 'decisions'].includes(k)).slice(0, 5).map(([k, val]) => `${k.replace(/_/g, ' ')}: ${typeof val === 'object' ? JSON.stringify(val) : val}`).join(' · ');
  app.innerHTML = `<h1>Every change leaves a <mark>receipt</mark>.</h1>
    <p class="sub">Append-only. Each receipt carries the hash of the one before it, so an edited or deleted row breaks the chain. Undo never deletes: it switches a decision off and rebuilds.</p>
    <div class="tiles"><div class="tile ${d.chain.ok ? 'hl' : ''}"><b>${d.chain.ok ? 'Intact' : 'BROKEN'}</b><span>hash chain over ${num(d.chain.receipts)} receipts${d.chain.ok ? '' : ', broken at #' + d.chain.broken_at}</span></div>
      <div class="tile"><b>${num(st.decision)}</b><span>reviewer ${st.decision === 1 ? 'decision' : 'decisions'} stored</span><em>undone ones are kept, switched off</em></div>
      <div class="tile"><b>${num(st.mapping)}</b><span>options mapped to a variant</span><em>${num(st.signature_slot)} slot facts kept with their evidence</em></div>
      <div class="tile dark"><b>${num(st.product)}</b><span>products · ${num(st.variant)} variants in the store</span></div></div>
    <div class="frame" style="margin-top:18px"><div class="body"><table><tr><th class="num">#</th><th>When (UTC)</th><th>Who</th><th>Action</th><th>Subject</th><th>Detail</th><th>Hash</th></tr>
      ${d.receipts.map(r => `<tr><td class="num">${r.id}</td><td class="mono nw">${esc(r.ts.replace('T', ' ').replace('Z', ''))}</td><td class="nw">${esc(r.actor)}</td><td><span class="pill ${r.action === 'undo' ? 'red' : r.action === 'build' || r.action === 'ingest' ? 'grey' : 'v'}">${esc(r.action)}</span></td>
        <td>${esc(r.subject)}</td><td style="color:var(--mute);font-size:12.5px">${esc(short(r.detail))}</td><td class="mono" style="color:var(--mute)">${r.hash.slice(0, 10)}…</td></tr>`).join('')}</table></div></div>`;
}

// ---------------------------------------------------------------------------------- router
// ------------------------------------------------------------------------------------ tour
// Ten steps through the demo. Each step sets the state it needs, so the tour can be
// started from anywhere and replayed.
async function show(hash) {
  if (location.hash === hash || (!location.hash && hash === '#/')) return route();
  history.replaceState(null, '', hash);
  return route();
}
async function firstCard(vertical, city, q) {
  const r = await api(`search?vertical=${vertical}&city=${encodeURIComponent(city)}&q=${encodeURIComponent(q)}&days=${S.days}&profile=${S.profile}`);
  return r.cards.length ? r.cards[0].id : null;
}
const burj = () => Object.assign(S, {vertical: 'sightseeing', city: 'Dubai', q: 'burj', days: 14, profile: 'balanced', sort: 'recommended'});
const waitFor = async sel => { for (let i = 0; i < 60 && !$(sel); i++) await new Promise(r => setTimeout(r, 50)); return $(sel); };
const TOUR = [
  {t: 'What suppliers send', d: 'Six suppliers, one tower, dozens of listings. The same ticket has many names, and different tickets have almost the same name.',
   go: async () => { burj(); S.view = 'before'; await show('#/'); }},
  {t: 'One card per product', d: 'SameSame groups every listing of the tower into one product. The card leads with the best offer of one variant, and five bars show why it ranks here.',
   go: async () => { burj(); S.view = 'after'; await show('#/'); }},
  {t: 'Match the product, keep the difference', d: 'Inside the product, tickets with transfers, prime hours or another level stay separate variants. A price is only ever compared with the same thing.',
   go: async () => { burj(); const id = await firstCard('sightseeing', 'Dubai', 'burj'); if (id) await show('#/p/' + id); }},
  {t: 'Every position has a reason', d: 'An offer that is beaten on every term is dropped and says by whom. Every other offer says what the extra money buys, and the price at which it would lead.',
   go: async () => { burj(); const id = await firstCard('sightseeing', 'Dubai', 'burj'); if (id) await show('#/p/' + id); const v = await waitFor('.variant'); if (v) window.scrollTo(0, v.getBoundingClientRect().top + window.scrollY - 86); }},
  {t: 'Ask why', d: 'Same product: judged by probability. Different variant: judged by logic, because one stated fact differs. So these two prices are never compared: arithmetic stays inside a variant.',
   go: async () => { burj(); const id = await firstCard('sightseeing', 'Dubai', 'burj'); if (!id) return; await show('#/p/' + id); await waitFor('.variant');
     const vs = $$('.variant'); const a = vs[0] && $('[data-cmp]', vs[0]), b = vs[1] && $('[data-cmp]', vs[1]); if (a && b) await openWhy(a.dataset.cmp, b.dataset.cmp); }},
  {t: 'Live search', d: 'Suppliers answer again with new prices. Nothing is matched again: each offer is found by its id and the Go ranker orders the response in milliseconds.',
   go: async () => { const mine = tourAt; burj(); const id = await firstCard('sightseeing', 'Dubai', 'burj'); if (!id) return; await show('#/p/' + id); const b = await waitFor('#live'); if (!b) return;
     // show the cached order and the button for a moment, then press it
     const top = () => window.scrollTo(0, $('.vhead').getBoundingClientRect().top + window.scrollY - 86);
     top(); b.classList.add('pulse'); await new Promise(r => setTimeout(r, 1600));
     if (tourAt !== mine || !document.body.contains(b)) return;
     b.classList.remove('pulse'); b.click(); await waitFor('.livestrip'); if (tourAt === mine && $('.vhead')) top(); }},
  {t: 'Hotels: siblings stay apart', d: 'Atlantis The Palm and Atlantis The Royal share a name and a beach. They remain two hotels, and inside each one, rooms are mapped by class, bed, view and board.',
   go: async () => { Object.assign(S, {vertical: 'hotel', city: 'Dubai', q: 'atlantis', view: 'after', days: 14, profile: 'balanced', sort: 'recommended'}); await show('#/'); }},
  {t: 'Not sure? Ask once', d: 'What cannot be proven is still sold, on its own, and a question goes to the review desk. One answer about a phrase or a supplier habit clears every listing that uses it.',
   go: async () => { S.rv = ''; await show('#/review'); }},
  {t: 'Proof', d: 'Measured on cities the model never saw, against three baselines, with the cost of a wrong match counted from the buyer’s side.',
   go: async () => { await show('#/proof'); }},
  {t: 'Receipts', d: 'Every build and every human decision is a receipt chained to the one before it. Undo switches a decision off; nothing is deleted.',
   go: async () => { await show('#/audit'); }},
];
let tourAt = -1;
async function tour(i) {
  const bar = $('#tour');
  if (i < 0 || i >= TOUR.length) { tourAt = -1; bar.hidden = true; document.body.classList.remove('touring'); return; }
  tourAt = i; document.body.classList.add('touring'); $('#toast').hidden = true;
  const st = TOUR[i];
  bar.innerHTML = `<span class="n">${i + 1} / ${TOUR.length}</span><div><h4>${esc(st.t)}</h4><p>${esc(st.d)}</p></div>
    <div class="go"><button class="btn" data-t="${i - 1}" ${i ? '' : 'disabled'}>Back</button><button class="btn next" data-t="${i + 1}">${i + 1 < TOUR.length ? 'Next' : 'Finish'}</button><button class="btn" data-t="-1" title="Close the tour">✕</button></div>`;
  bar.hidden = false;
  $$('button', bar).forEach(b => { b.onclick = () => tour(Number(b.dataset.t)); });
  try { await st.go(); } catch (e) { toast(esc(e.message)); }
}
$('#tour-start').onclick = () => tour(0);

async function route() {
  $('#modal').hidden = true; S.pick = null;
  try { if (!S.meta) await refreshMeta(); } catch (e) { app.innerHTML = fail(e); return; }
  const h = location.hash || '#/';
  if (h.startsWith('#/p/')) return viewProduct(decodeURIComponent(h.slice(4)));
  if (h === '#/review') return viewReview();
  if (h === '#/proof') return viewProof();
  if (h === '#/audit') { await refreshMeta(); return viewAudit(); }
  return viewSearch();
}
window.addEventListener('keydown', e => {
  if (e.key === 'Escape') $('#modal').hidden = true;
  if (tourAt >= 0 && !/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) {
    if (e.key === 'ArrowRight') tour(tourAt + 1);
    if (e.key === 'ArrowLeft' && tourAt > 0) tour(tourAt - 1);
  }
});
window.addEventListener('hashchange', route);
route();
