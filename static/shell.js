/* CARBON OS · WORKSPACE SHELL — mobile tab bar + "More" sheet, drawer scrim, command palette (Ctrl/Cmd+K), 3-line polish. */
(() => {
'use strict';
const D = document, $ = id => D.getElementById(id), qa = (s, r = D) => [...r.querySelectorAll(s)];
const sfx = () => window.__fxSfx || {};
const shell = $('app-screen'); if (!shell) return;
const appVisible = () => !shell.classList.contains('hidden');
const sync = () => D.body.classList.toggle('app-on', appVisible());
sync(); new MutationObserver(sync).observe(shell, { attributes: true, attributeFilter: ['class'] });

/* ---------- soft page transition ---------- */
if (typeof navigate === 'function') {
  const nav = window.navigate;
  window.navigate = function () { const before = D.querySelector('.view:not(.hidden)'), r = nav.apply(this, arguments), now = D.querySelector('.view:not(.hidden)'); if (now && now !== before) { now.classList.remove('v-in'); void now.offsetWidth; now.classList.add('v-in'); sfx().whoosh?.(); } return r; };
}

/* ---------- drawer scrim + swipe to close ---------- */
const sb = $('sidebar');
if (sb) {
  const scrim = D.createElement('div'); scrim.className = 'side-scrim'; scrim.setAttribute('aria-hidden', 'true'); sb.after(scrim);
  const shut = () => sb.classList.remove('open'); scrim.addEventListener('click', shut); addEventListener('keydown', e => { if (e.key === 'Escape') shut(); });
  let x0 = 0, y0 = 0; sb.addEventListener('touchstart', e => { x0 = e.touches[0].clientX; y0 = e.touches[0].clientY; }, { passive: true });
  sb.addEventListener('touchend', e => { const t = e.changedTouches[0]; if (t.clientX - x0 < -60 && Math.abs(t.clientY - y0) < 50) shut(); }, { passive: true });
}

/* ---------- mobile tab bar + More sheet ---------- */
const TABS = [['overview', '◫', 'Home'], ['knowledge', '▤', 'Knowledge'], ['assistant', '✳', 'Ask', 'fab'], ['history', '◷', 'History']];
const bar = D.createElement('nav'); bar.className = 'mtab'; bar.setAttribute('aria-label', 'Workspace navigation');
bar.innerHTML = '<i class="mt-glider" aria-hidden="true"></i>' + TABS.map(t => `<button type="button" class="mt-b${t[3] ? ' mt-fab' : ''}" data-v="${t[0]}" aria-label="${t[2]}"><b aria-hidden="true">${t[1]}</b><span>${t[2]}</span></button>`).join('') + '<button type="button" class="mt-b" id="mt-more" aria-label="More"><b aria-hidden="true">⋯</b><span>More</span></button>';
D.body.append(bar);
const sheet = D.createElement('div'); sheet.className = 'msheet'; sheet.setAttribute('role', 'dialog'); sheet.setAttribute('aria-modal', 'true'); sheet.setAttribute('aria-label', 'All workspace pages');
sheet.innerHTML = '<div class="msheet-back"></div><div class="msheet-panel"><div class="ms-grab"></div><div class="ms-user"><i id="ms-av">U</i><div><b id="ms-name">Your workspace</b><small id="ms-plan"></small></div><button type="button" id="ms-out">Sign out</button></div><div id="ms-body"></div></div>';
D.body.append(sheet);
const glider = bar.querySelector('.mt-glider'), btns = qa('.mt-b', bar), navItems = () => qa('.nav-item[data-view]');
const activeView = () => D.querySelector('.nav-item.active')?.dataset.view || 'overview';
function paint() {
  const v = activeView(); let on = null; btns.forEach(b => { const is = b.dataset.v === v; b.classList.toggle('on', is); if (is && !b.classList.contains('mt-fab')) on = b; });
  const more = $('mt-more'); more.classList.toggle('on', !btns.some(b => b.dataset.v === v)); const t = on || (more.classList.contains('on') ? more : null);
  if (t && bar.offsetWidth) { glider.style.width = t.offsetWidth - 8 + 'px'; glider.style.transform = `translateX(${t.offsetLeft + 4}px)`; glider.style.opacity = 1; } else glider.style.opacity = 0;
}
navItems().forEach(n => new MutationObserver(paint).observe(n, { attributes: true, attributeFilter: ['class'] })); addEventListener('resize', paint); setTimeout(paint, 500);
btns.forEach(b => b.addEventListener('click', () => { navigator.vibrate?.(8); if (b.dataset.v) window.navigate(b.dataset.v); else openSheet(); }));
const label = n => [...n.childNodes].filter(x => x.nodeType === 3).map(x => x.textContent).join('').trim();
function buildSheet() {
  const all = navItems().filter(n => !n.classList.contains('hidden'));
  $('ms-body').innerHTML = '<div class="ms-h">ALL PAGES</div><div class="ms-grid">' + all.map(n => { const lock = n.classList.contains('locked'), plan = n.dataset.minPlan; return `<button type="button" class="ms-it${n.classList.contains('active') ? ' on' : ''}${lock ? ' lock' : ''}" data-v="${n.dataset.view}"><b>${n.querySelector('.nav-icon')?.textContent || '•'}</b>${label(n)}${plan ? `<em>${plan === 'Pro' ? 'PRO' : 'BIZ'}</em>` : ''}</button>`; }).join('') + '</div>';
  const nm = ($('sidebar-business')?.textContent || 'Your workspace').trim(); $('ms-name').textContent = nm; $('ms-plan').textContent = $('user-plan')?.textContent || ''; $('ms-av').textContent = nm.slice(0, 1).toUpperCase();
}
let prev = null;
function openSheet() { D.body.classList.add('sheet-open'); buildSheet(); prev = D.activeElement; sheet.classList.add('open'); sfx().whoosh?.(); sheet.querySelector('.ms-it')?.focus({ preventScroll: true }); }
function closeSheet() { D.body.classList.remove('sheet-open'); sheet.classList.remove('open', 'dragging'); sheet.querySelector('.msheet-panel').style.removeProperty('--drag'); prev?.focus?.({ preventScroll: true }); }
sheet.querySelector('.msheet-back').addEventListener('click', closeSheet);
sheet.addEventListener('click', e => { const it = e.target.closest('.ms-it'); if (it) { closeSheet(); navigator.vibrate?.(8); window.navigate(it.dataset.v); } });
$('ms-out').addEventListener('click', () => { closeSheet(); $('logout-btn')?.click(); });
addEventListener('keydown', e => { if (e.key === 'Escape' && sheet.classList.contains('open')) closeSheet(); });
{ const p = sheet.querySelector('.msheet-panel'); let y0 = 0, dy = 0, on = false;
  p.addEventListener('touchstart', e => { if (p.scrollTop > 0) return; y0 = e.touches[0].clientY; dy = 0; on = true; sheet.classList.add('dragging'); }, { passive: true });
  p.addEventListener('touchmove', e => { if (!on) return; dy = Math.max(0, e.touches[0].clientY - y0); p.style.setProperty('--drag', dy + 'px'); }, { passive: true });
  p.addEventListener('touchend', () => { if (!on) return; on = false; sheet.classList.remove('dragging'); if (dy > 110) closeSheet(); else p.style.setProperty('--drag', '0px'); }, { passive: true }); }

/* ---------- command palette ---------- */
const acts = D.querySelector('.top-actions'), mac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
if (acts) acts.insertAdjacentHTML('afterbegin', `<button type="button" class="cmdk-btn" id="cmdk-open" aria-label="Jump to a page"><b>⌕</b><span>Jump to…</span><kbd>${mac ? '⌘' : 'Ctrl'} K</kbd></button>`);
const pal = D.createElement('div'); pal.className = 'cmdk'; pal.setAttribute('role', 'dialog'); pal.setAttribute('aria-modal', 'true'); pal.setAttribute('aria-label', 'Jump to a page');
pal.innerHTML = '<div class="cmdk-box"><div class="cmdk-in"><b aria-hidden="true">⌕</b><input id="cmdk-input" type="text" autocomplete="off" spellcheck="false" placeholder="Jump to a page, or type a question to ask Carbon"></div><div class="cmdk-list" id="cmdk-list" role="listbox"></div><div class="cmdk-foot"><span><kbd>↑</kbd><kbd>↓</kbd>move</span><span><kbd>Enter</kbd>open</span><span><kbd>Esc</kbd>close</span></div></div>';
D.body.append(pal);
const inp = $('cmdk-input'), list = $('cmdk-list'); let sel = 0, rows = [], back = null;
function draw() {
  const q = inp.value.trim(), ql = q.toLowerCase();
  rows = navItems().filter(b => !b.classList.contains('hidden')).map(b => ({ ic: b.querySelector('.nav-icon')?.textContent || '•', label: label(b), note: b.classList.contains('locked') ? 'Requires ' + b.dataset.minPlan : (b.classList.contains('active') ? 'Current page' : ''), run: () => window.navigate(b.dataset.view) })).filter(r => !ql || r.label.toLowerCase().includes(ql));
  if (q) rows.unshift({ ic: '✳', label: `Ask Carbon: “${q.length > 60 ? q.slice(0, 60) + '…' : q}”`, note: 'Open assistant', run: () => { window.navigate('assistant'); const qi = $('question-input'); if (qi) { qi.value = q; qi.focus(); } } });
  sel = Math.min(sel, Math.max(0, rows.length - 1)); list.replaceChildren();
  if (!rows.length) { const e = D.createElement('div'); e.className = 'cmdk-empty'; e.textContent = 'No matching pages.'; list.append(e); return; }
  rows.forEach((r, i) => { const b = D.createElement('button'); b.type = 'button'; b.className = 'cmdk-it'; b.setAttribute('role', 'option'); b.setAttribute('aria-selected', String(i === sel)); b.innerHTML = '<span class="ic"></span><span></span>' + (r.note ? '<small></small>' : ''); b.children[0].textContent = r.ic; b.children[1].textContent = r.label; if (r.note) b.children[2].textContent = r.note; b.addEventListener('mousemove', () => { sel = i; mark(); }); b.addEventListener('click', () => go(i)); list.append(b); });
}
function mark() { qa('.cmdk-it', list).forEach((b, i) => { b.setAttribute('aria-selected', String(i === sel)); if (i === sel) b.scrollIntoView({ block: 'nearest' }); }); }
function go(i) { const r = rows[i]; if (!r) return; close(); sfx().click?.(); r.run(); }
function open() { if (!appVisible() || pal.classList.contains('open')) return; back = D.activeElement; inp.value = ''; sel = 0; draw(); pal.classList.add('open'); sfx().whoosh?.(); setTimeout(() => inp.focus(), 30); }
function close() { if (!pal.classList.contains('open')) return; pal.classList.remove('open'); back?.focus?.(); }
inp.addEventListener('input', () => { sel = 0; draw(); });
inp.addEventListener('keydown', e => { if (e.key === 'ArrowDown') { e.preventDefault(); sel = (sel + 1) % Math.max(1, rows.length); mark(); } else if (e.key === 'ArrowUp') { e.preventDefault(); sel = (sel - 1 + rows.length) % Math.max(1, rows.length); mark(); } else if (e.key === 'Enter') { e.preventDefault(); go(sel); } else if (e.key === 'Escape') { e.preventDefault(); close(); } else if (e.key === 'Tab') e.preventDefault(); });
pal.addEventListener('pointerdown', e => { if (e.target === pal) close(); });
addEventListener('keydown', e => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); pal.classList.contains('open') ? close() : open(); } });
D.addEventListener('click', e => { if (e.target.closest?.('#cmdk-open')) open(); });

/* ---------- greeting follows the clock ---------- */
const wh = D.querySelector('#view-overview .welcome-row h1'), bz = $('sidebar-business');
const greet = () => { if (!wh) return; const h = new Date().getHours(), g = h < 5 ? 'Working late' : h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening', b = (bz?.textContent || '').trim(), dot = D.createElement('span'); dot.className = 'accent-period'; dot.textContent = '.'; wh.replaceChildren(g + (b && b !== 'Your business' ? ', ' + b : ''), dot); };
if (wh) { greet(); if (bz) new MutationObserver(greet).observe(bz, { childList: true, characterData: true, subtree: true }); }
})();
