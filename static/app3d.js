/* CARBON OS · WORKSPACE 3D — tilt cards, 3D view transitions, ambient parallax, mobile tab bar + sheet. Loads after polish.js. */
(() => {
'use strict';
const D = document, $ = id => D.getElementById(id), qa = (s, r = D) => [...r.querySelectorAll(s)];
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
const gentle = window.__reduce ?? matchMedia('(prefers-reduced-motion: reduce)').matches;
const sfx = () => window.__fxSfx || {};
const shell = $('app-screen'); if (!shell) return;

/* ---------- body flag: app visible ---------- */
let bar, sheet; // created below; sync() also gates them so they can never show on the landing page
const sync = () => {
  const on = !shell.classList.contains('hidden');
  D.body.classList.toggle('app-on', on);
  if (bar) bar.hidden = !on;
  if (sheet) { sheet.hidden = !on; if (!on && sheet.classList.contains('open')) closeSheet(); }
};
new MutationObserver(sync).observe(shell, { attributes: true, attributeFilter: ['class'] });

/* ---------- ambient parallax ---------- */
if (!gentle) { let raf = 0, x = 0, y = 0; addEventListener('pointermove', e => { if (e.pointerType === 'touch') return; x = e.clientX / innerWidth - .5; y = e.clientY / innerHeight - .5; if (!raf) raf = requestAnimationFrame(() => { raf = 0; shell.style.setProperty('--px', (x * 2).toFixed(3)); shell.style.setProperty('--py', (y * 2).toFixed(3)); }); }, { passive: true }); }

/* ---------- 3D tilt cards (mouse hover, or press-and-drag on touch) ---------- */
const TILT = '.metric-card,.plan-card,.hero-card,.step-card,.module-card';
const mark = () => qa(TILT, shell).forEach(c => { if (!c.dataset.t3) { c.dataset.t3 = '1'; const g = D.createElement('i'); g.className = 't3-glare'; g.setAttribute('aria-hidden', 'true'); c.append(g); } });
mark(); { let q = 0; new MutationObserver(() => { if (!q) q = requestAnimationFrame(() => { q = 0; mark(); }); }).observe(shell, { childList: true, subtree: true }); }
let live = null;
function tilt(c, e) {
  const r = c.getBoundingClientRect(), px = clamp((e.clientX - r.left) / r.width), py = clamp((e.clientY - r.top) / r.height), amp = c.classList.contains('hero-card') ? 3.2 : 8;
  c.style.setProperty('--ty', ((px - .5) * amp * 2).toFixed(2) + 'deg'); c.style.setProperty('--tx', ((.5 - py) * amp * 2).toFixed(2) + 'deg');
  c.style.setProperty('--gx', (px * 100).toFixed(1) + '%'); c.style.setProperty('--gy', (py * 100).toFixed(1) + '%'); c.classList.add('t3-live');
}
function rest(c) { if (!c) return; c.classList.remove('t3-live'); c.style.setProperty('--tx', '0deg'); c.style.setProperty('--ty', '0deg'); }
if (!gentle) {
  D.addEventListener('pointermove', e => {
    if (e.pointerType === 'touch' && !live) return;
    const touch = e.pointerType === 'touch', c = touch ? live : e.target.closest?.('[data-t3]');
    if (!touch && live && c !== live) { rest(live); live = null; }
    if (c) { live = c; tilt(c, e); }
  }, { passive: true });
  D.addEventListener('pointerdown', e => { if (e.pointerType !== 'touch') return; const c = e.target.closest?.('[data-t3]'); if (c) { live = c; tilt(c, e); } }, { passive: true });
  const up = () => { if (live) { rest(live); live = null; } };
  D.addEventListener('pointerup', up, { passive: true }); D.addEventListener('pointercancel', up, { passive: true }); D.documentElement.addEventListener('mouseleave', up);
}

/* ---------- 3D view transition (wraps app.js navigate) ---------- */
if (typeof window.navigate === 'function') {
  const nav = window.navigate;
  window.navigate = function (v) {
    const before = D.querySelector('.view:not(.hidden)'), r = nav.apply(this, arguments), now = D.querySelector('.view:not(.hidden)');
    if (now && now !== before) { now.classList.remove('v-in'); void now.offsetWidth; now.classList.add('v-in'); setTimeout(() => now.classList.remove('v-in'), 1100); sfx().whoosh?.(); }
    return r;
  };
}

/* ---------- MOBILE: bottom tab bar + "More" sheet ---------- */
const TABS = [['overview', '◫', 'Home'], ['knowledge', '▤', 'Knowledge'], ['assistant', '✳', 'Ask', 'fab'], ['history', '◷', 'History']];
bar = D.createElement('nav'); bar.className = 'mtab'; bar.setAttribute('aria-label', 'Workspace navigation');
bar.innerHTML = '<i class="mt-glider" aria-hidden="true"></i>' + TABS.map(t => `<button type="button" class="mt-b${t[3] ? ' mt-fab' : ''}" data-v="${t[0]}" aria-label="${t[2]}"><b aria-hidden="true">${t[1]}</b><span>${t[2]}</span></button>`).join('') + '<button type="button" class="mt-b" id="mt-more" aria-label="More"><b aria-hidden="true">⋯</b><span>More</span></button>';
D.body.append(bar);
sheet = D.createElement('div'); sheet.className = 'msheet'; sheet.setAttribute('role', 'dialog'); sheet.setAttribute('aria-modal', 'true'); sheet.setAttribute('aria-label', 'All workspace pages'); sheet.setAttribute('aria-hidden', 'true'); sheet.inert = true;
sheet.innerHTML = '<div class="msheet-back"></div><div class="msheet-panel"><div class="ms-grab"></div><div class="ms-user"><i id="ms-av">U</i><div><b id="ms-name">Your workspace</b><small id="ms-plan">Basic plan</small></div><button type="button" id="ms-out">Sign out</button></div><div id="ms-body"></div></div>';
D.body.append(sheet); sync();
const glider = bar.querySelector('.mt-glider'), btns = qa('.mt-b', bar);
function activeView() { return D.querySelector('.nav-item.active')?.dataset.view || 'overview'; }
function paint() {
  const v = activeView(); let on = null;
  btns.forEach(b => { const is = b.dataset.v === v; b.classList.toggle('on', is); if (is && !b.classList.contains('mt-fab')) on = b; });
  const more = $('mt-more'); more.classList.toggle('on', !on && !btns.some(b => b.dataset.v === v));
  const t = on || (more.classList.contains('on') ? more : null);
  if (t && bar.offsetWidth) { glider.style.width = t.offsetWidth - 8 + 'px'; glider.style.transform = `translateX(${t.offsetLeft + 4}px)`; glider.style.opacity = 1; } else glider.style.opacity = 0;
}
const navItems = () => qa('.nav-item[data-view]');
navItems().forEach(n => new MutationObserver(paint).observe(n, { attributes: true, attributeFilter: ['class'] }));
addEventListener('resize', paint); setTimeout(paint, 400);
btns.forEach(b => b.addEventListener('click', () => { try { navigator.vibrate?.(8); } catch { } sfx().click?.(); if (b.dataset.v) window.navigate(b.dataset.v); else openSheet(); }));
function buildSheet() {
  const groups = {}; navItems().forEach(n => { const g = n.closest('.nav-group, .nav-section')?.querySelector('.nav-label, .nav-section-title')?.textContent?.trim() || 'More'; (groups[g] = groups[g] || []).push(n); });
  const ic = n => n.querySelector('.nav-icon')?.textContent || '•';
  const label = n => [...n.childNodes].filter(x => x.nodeType === 3).map(x => x.textContent).join('').trim();
  const body = $('ms-body'), all = navItems().filter(n => !n.classList.contains('hidden'));
  body.innerHTML = '<div class="ms-h">ALL PAGES</div><div class="ms-grid">' + all.map(n => { const lock = n.classList.contains('locked'), plan = n.dataset.minPlan; return `<button type="button" class="ms-it${n.classList.contains('active') ? ' on' : ''}${lock ? ' lock' : ''}" data-v="${n.dataset.view}"><b>${ic(n)}</b>${label(n)}${plan ? `<em class="${plan === 'Pro' ? 'P' : 'B'}">${plan === 'Pro' ? 'PRO' : 'BIZ'}</em>` : ''}</button>`; }).join('') + '</div>';
  $('ms-name').textContent = $('sidebar-business')?.textContent || 'Your workspace'; $('ms-plan').textContent = $('user-plan')?.textContent || ''; $('ms-av').textContent = ($('sidebar-business')?.textContent || 'U').trim().slice(0, 1).toUpperCase();
}
let prevFocus = null;
function openSheet() { D.body.classList.add('sheet-open'); buildSheet(); prevFocus = D.activeElement; sheet.inert = false; sheet.removeAttribute('aria-hidden'); sheet.classList.add('open'); sfx().whoosh?.(); sheet.querySelector('.ms-it')?.focus({ preventScroll: true }); }
function closeSheet() { D.body.classList.remove('sheet-open'); sheet.classList.remove('open', 'dragging'); sheet.inert = true; sheet.setAttribute('aria-hidden', 'true'); sheet.querySelector('.msheet-panel').style.removeProperty('--drag'); prevFocus?.focus?.({ preventScroll: true }); }
sheet.querySelector('.msheet-back').addEventListener('click', closeSheet);
sheet.addEventListener('click', e => { const it = e.target.closest('.ms-it'); if (it) { closeSheet(); navigator.vibrate?.(8); sfx().click?.(); window.navigate(it.dataset.v); } });
$('ms-out').addEventListener('click', () => { closeSheet(); $('logout-btn')?.click(); });
addEventListener('keydown', e => {
  if (!sheet.classList.contains('open')) return;
  if (e.key === 'Escape') closeSheet();
  else if (e.key === 'Tab') { const f = qa('button', sheet).filter(b => b.offsetParent !== null); if (!f.length) return; const a = f[0], z = f[f.length - 1];
    if (e.shiftKey && D.activeElement === a) { e.preventDefault(); z.focus(); } else if (!e.shiftKey && D.activeElement === z) { e.preventDefault(); a.focus(); } else if (!sheet.contains(D.activeElement)) { e.preventDefault(); a.focus(); } }
});
// drag the sheet down to dismiss
{ const p = sheet.querySelector('.msheet-panel'); let y0 = 0, dy = 0, on = false;
  p.addEventListener('touchstart', e => { if (p.scrollTop > 0) return; y0 = e.touches[0].clientY; dy = 0; on = true; sheet.classList.add('dragging'); }, { passive: true });
  p.addEventListener('touchmove', e => { if (!on) return; dy = Math.max(0, e.touches[0].clientY - y0); p.style.setProperty('--drag', dy + 'px'); }, { passive: true });
  p.addEventListener('touchend', () => { if (!on) return; on = false; sheet.classList.remove('dragging'); if (dy > 110) closeSheet(); else p.style.setProperty('--drag', '0px'); }, { passive: true }); }
})();