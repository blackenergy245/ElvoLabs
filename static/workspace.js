/* CARBON OS · WORKSPACE MOTION — choreographed page entrances, a sliding rail indicator with the landing page's
   light beam, count-up numbers, "start here" guidance, a live pipeline while Carbon thinks. Load after shell.js. */
(() => {
'use strict';
const D = document, $ = id => D.getElementById(id), qa = (s, r = D) => [...r.querySelectorAll(s)];
const app = $('app-screen'); if (!app) return;
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const E = 'cubic-bezier(.2,.8,.2,1)';
const shown = () => !app.classList.contains('hidden');

/* ---------- entrance: blocks rise and un-blur in sequence, rows inside them follow ---------- */
const ROWS = '.metric-card,.step-card,.module-card,.suggestion,.knowledge-stat,.pipeline-step,.prompt-suggestions button,.document-row,.history-row,.plan-card,.market-row';
function enter(view, withRail) {
  if (reduce || !view) return;
  const blocks = [...view.children].flatMap(c => c.matches('.page-intro,.welcome-row,.assistant-header') ? [...c.querySelectorAll('h1,p,.date-chip')] : c.matches('.knowledge-layout,.assistant-layout,.peak-layout') ? [...c.children] : [c]);
  if (withRail) blocks.unshift(...qa('.sidebar .side-brand,.sidebar .workspace-switch,.sidebar .nav-item:not(.hidden),.sidebar .user-card', app));
  let i = 0;
  blocks.slice(0, 40).forEach(b => {
    b.animate([{ opacity: 0, transform: 'translateY(16px)', filter: 'blur(5px)' }, { opacity: 1, transform: 'none', filter: 'blur(0)' }], { duration: 760, delay: i++ * 55, easing: E, fill: 'backwards' });
    qa(ROWS, b).slice(0, 8).forEach((r, k) => r.animate([{ opacity: 0, transform: 'translateY(10px)' }, { opacity: 1, transform: 'none' }], { duration: 620, delay: i * 55 + 120 + k * 60, easing: E, fill: 'backwards' }));
  });
}
const views = qa('.view', app);
views.forEach(v => new MutationObserver(() => { if (!v.classList.contains('hidden') && v.__was !== true) { v.__was = true; enter(v); route(); } else if (v.classList.contains('hidden')) v.__was = false; }).observe(v, { attributes: true, attributeFilter: ['class'] }));
views.forEach(v => { v.__was = !v.classList.contains('hidden'); });
new MutationObserver(() => { /* ---------- line icons for the rail (kept separate from .nav-icon, which the command palette reads) ---------- */
const I = {
  overview: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  knowledge: '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 8h8M8 12h8M8 16h5"/>',
  assistant: '<path d="M12 3v18M3 12h18M5.6 5.6l12.8 12.8M18.4 5.6 5.6 18.4"/>',
  history: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  competitors: '<path d="M5 5l14 14M19 5 5 19"/>',
  market: '<circle cx="11" cy="11" r="6"/><path d="m20 20-4.5-4.5"/>',
  risk: '<path d="M12 3 2 20h20L12 3z"/><path d="M12 10v4M12 17h.01"/>',
  performance: '<circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor" stroke="none" opacity=".5"/>',
  customer: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6"/>',
  exec: '<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 13h7M9 17h5"/>',
  advisor: '<circle cx="12" cy="12" r="9"/><path d="m15.5 8.5-2 5-5 2 2-5z"/>',
  plans: '<rect x="3" y="6" width="18" height="13" rx="2"/><path d="M3 10h18"/>',
  admin: '<path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6z"/>',
};
qa('#app-screen .nav-item[data-view]').forEach(n => {
  if (n.querySelector('.ws-ico,.ws-ico-txt')) return; const v = n.dataset.view;
  n.insertAdjacentHTML('afterbegin', v === 'financial' ? '<span class="ws-ico-txt" aria-hidden="true">Rs</span>' : `<svg class="ws-ico" viewBox="0 0 24 24" aria-hidden="true">${I[v] || I.overview}</svg>`);
});
qa('#app-screen .plan-lock-label').forEach(l => l.classList.add(/pro/i.test(l.textContent) ? 'pro' : 'biz'));

/* ---------- assistant: light beam behind the answer + an evidence drawer built from the cited sources ---------- */
const chatPanel = D.querySelector('#app-screen .chat-panel'), aside = D.querySelector('#app-screen .assistant-aside'), msgs = $('chat-messages');
const av = $('view-assistant'); if (av && !reduce && !av.querySelector('.ws-cbeam')) av.insertAdjacentHTML('afterbegin', '<i class="ws-cbeam" aria-hidden="true"></i>');
if (aside && msgs && !aside.querySelector('.ws-evidence')) {
  const drawer = D.createElement('section'); drawer.className = 'panel ws-evidence'; drawer.hidden = true; aside.prepend(drawer);
  const DOC = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 1.5h5.5L13 5v9.5H4z"/><path d="M9 1.5V5h4"/></svg>';
  const esc = s => s.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const build = () => {
    const lastA = [...msgs.querySelectorAll('.message.assistant')].pop(), chips = lastA ? [...lastA.querySelectorAll('.source-chip')] : [];
    if (!chips.length) { drawer.hidden = true; return; }
    const items = chips.map(c => c.textContent.replace(/^\s*▤\s*/, '').trim()).map(t => { const m = t.match(/^(.*?)(?:\s*·\s*p\.(.+))?$/); return { file: m[1], page: m[2] }; });
    drawer.hidden = false;
    drawer.innerHTML = `<div class="ws-ev-head"><div><h3>Evidence drawer</h3><div class="ws-ev-sub">${items.length} cited source${items.length > 1 ? 's' : ''} for the latest answer</div></div></div>`
      + items.map((it, i) => `<div class="ws-ev-item" style="animation-delay:${i * 70}ms" data-i="${i}"><header>${DOC}<span>${esc(it.file)}</span>${it.page ? `<small>· Page ${esc(it.page)}</small>` : ''}<i></i></header></div>`).join('')
      + '<div class="ws-ev-foot">Each source links to the file and page in your knowledge base.</div>';
    chips.forEach((c, i) => { c.onmouseenter = () => drawer.querySelector(`[data-i="${i}"]`)?.classList.add('ws-hl'); c.onmouseleave = () => drawer.querySelector(`[data-i="${i}"]`)?.classList.remove('ws-hl'); });
  };
  new MutationObserver(build).observe(msgs, { childList: true, subtree: true }); build();
}

if (shown()) { enter(D.querySelector('#app-screen .view:not(.hidden)'), true); requestAnimationFrame(rail); } }).observe(app, { attributes: true, attributeFilter: ['class'] });

/* ---------- route line under the top bar + title that slides in ---------- */
const top = D.querySelector('#app-screen .topbar');
const line = D.createElement('i'); line.className = 'ws-route'; line.setAttribute('aria-hidden', 'true'); top?.append(line);
function route() { if (reduce) return; line.classList.remove('go'); void line.offsetWidth; line.classList.add('go'); }
const title = $('page-title');
if (title && !reduce) new MutationObserver(() => title.animate([{ opacity: 0, transform: 'translateY(6px)', filter: 'blur(3px)' }, { opacity: 1, transform: 'none', filter: 'blur(0)' }], { duration: 500, easing: E })).observe(title, { childList: true, characterData: true, subtree: true });
addEventListener('scroll', () => top?.classList.toggle('ws-scrolled', scrollY > 8), { passive: true });

/* ---------- rail: a pill slides behind the active page; the light beam rides the rail's edge ---------- */
const area = D.querySelector('#app-screen .sidebar-scroll-area'), side = $('sidebar');
const pill = D.createElement('i'); pill.className = 'ws-pill'; pill.setAttribute('aria-hidden', 'true'); area?.prepend(pill);
const beam = D.createElement('i'); beam.className = 'ws-beam'; beam.setAttribute('aria-hidden', 'true'); side?.append(beam);
function rail() {
  const a = D.querySelector('#app-screen .nav-item.active'); if (!a || !area) { pill.style.opacity = beam.style.opacity = 0; return; }
  pill.style.opacity = beam.style.opacity = 1; pill.style.transform = `translateY(${a.offsetTop}px)`;
  const y = a.getBoundingClientRect().top - side.getBoundingClientRect().top; beam.style.transform = `translateY(${y - 1}px)`;
}
qa('#app-screen .nav-item').forEach(n => new MutationObserver(rail).observe(n, { attributes: true, attributeFilter: ['class'] }));
area?.addEventListener('scroll', rail, { passive: true }); addEventListener('resize', rail); setTimeout(rail, 300);

/* ---------- numbers count up to their new value ---------- */
const COUNT = ['metric-docs', 'metric-chunks', 'metric-queries', 'context-docs', 'kb-doc-count', 'kb-chunk-count'];
COUNT.forEach(id => {
  const el = $(id); if (!el) return; let from = parseInt(el.textContent, 10) || 0, busy = false;
  new MutationObserver(() => {
    if (busy) return; const txt = el.textContent, to = parseInt(txt.replace(/[^\d]/g, ''), 10); if (isNaN(to) || to === from) return;
    const tail = txt.replace(/^[\d,]+/, ''), a = from, t0 = performance.now(), dur = reduce ? 0 : 900; from = to;
    const step = t => { const p = dur ? Math.min(1, (t - t0) / dur) : 1, v = Math.round(a + (to - a) * (1 - Math.pow(1 - p, 3))); busy = true; el.textContent = v.toLocaleString() + tail; busy = false; if (p < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  }).observe(el, { childList: true, characterData: true, subtree: true });
});

/* ---------- guidance: mark the one step that matters next ---------- */
const num = id => parseInt(($(id)?.textContent || '0').replace(/[^\d]/g, ''), 10) || 0;
function guide() {
  const steps = qa('#view-overview .step-card'), docs = num('metric-docs'), asked = num('metric-queries');
  const next = docs === 0 ? 0 : asked === 0 ? 1 : -1;
  steps.forEach((s, i) => { const on = i === next; s.classList.toggle('ws-next', on); const h = s.querySelector('h4'); let t = h?.querySelector('.ws-tag'); if (on && h && !t) h.insertAdjacentHTML('beforeend', '<span class="ws-tag">Start here</span>'); if (!on) t?.remove(); });
  D.querySelector('#app-screen .drop-zone')?.classList.toggle('ws-invite', docs === 0);
}
['metric-docs', 'metric-queries'].forEach(id => $(id) && new MutationObserver(guide).observe($(id), { childList: true, characterData: true, subtree: true }));
guide();

/* ---------- drop zone: drawn dashed outline that marches when it wants a file ---------- */
const dz = D.querySelector('#app-screen .drop-zone');
if (dz) dz.insertAdjacentHTML('afterbegin', '<svg class="ws-dash" aria-hidden="true"><rect x="0" y="0" width="100%" height="100%" rx="12" ry="12"/></svg>');

/* ---------- composer: grows with the text, send lights up when ready ---------- */
const form = $('query-form'), ta = $('question-input');
if (form && ta) {
  const fit = () => { ta.style.height = 'auto'; ta.style.height = Math.min(200, ta.scrollHeight) + 'px'; form.classList.toggle('ws-ready', ta.value.trim().length > 2); };
  ta.addEventListener('input', fit); D.addEventListener('click', e => { if (e.target.closest('[data-prompt]')) setTimeout(fit, 0); }); fit();
  /* the pipeline beside the chat walks through its steps while Carbon works */
  const how = D.querySelector('#app-screen .how-panel');
  qa('.pipeline-step', how || D).forEach((s, i) => s.style.setProperty('--i', i));
  let stopT = 0;
  form.addEventListener('submit', () => {
    setTimeout(fit, 0); if (!how) return; how.classList.remove('ws-run'); void how.offsetWidth; how.classList.add('ws-run');
    clearTimeout(stopT); stopT = setTimeout(() => how.classList.remove('ws-run'), 9000);
  });
}

if (shown()) { enter(D.querySelector('#app-screen .view:not(.hidden)'), true); }
})()