/* CARBON OS · MOTION 3D — 3D loader, pointer-revealed background grid, hero light beam, scroll depth, card tilt,
   word-flip headlines, magnetic buttons, cursor ring, ripples. Styles live in motion3d.css. Load after shell.js. */
(() => {
'use strict';
const D = document, H = D.documentElement, $ = id => D.getElementById(id), qa = (s, r = D) => [...r.querySelectorAll(s)];
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v)), lerp = (a, b, t) => a + (b - a) * t;
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const fine = matchMedia('(hover:hover) and (pointer:fine)').matches;
H.classList.add(fine ? 'fx-fine' : 'fx-touch');

/* ---------- 3D loader: progress, status line, fly-through exit ---------- */
const ld = $('loader');
if (ld && $('ld3-fill')) {
  const fill = $('ld3-fill'), pct = $('ld3-pct'), msg = $('ld3-msg');
  const MSG = ['Waking the MetaBrain', 'Indexing evidence', 'Connecting modules', 'Opening your workspace'];
  let p = .04;
  const set = v => { fill.style.transform = `scaleX(${v.toFixed(3)})`; pct.textContent = Math.round(v * 100) + '%'; msg.textContent = MSG[Math.min(3, v * 4 | 0)]; };
  const run = () => { if (ld.classList.contains('hidden')) return set(1); p += ((D.readyState === 'complete' ? .97 : .88) - p) * .03; set(p); requestAnimationFrame(run); };
  run();
}

const root = $('landing-screen'); if (!root) return;
const live = () => !root.classList.contains('hidden');
let mx = innerWidth / 2, my = innerHeight / 3, moved = 0, nx = 0, ny = 0;
const point = (x, y) => { mx = x; my = y; moved = performance.now(); nx = x / innerWidth * 2 - 1; ny = y / innerHeight * 2 - 1; };
addEventListener('pointermove', e => point(e.clientX, e.clientY), { passive: true });
addEventListener('touchmove', e => { const t = e.touches[0]; if (t) point(t.clientX, t.clientY); }, { passive: true });

/* ---------- background grid revealed by a smooth lens that follows the pointer ---------- */
const bg = D.createElement('div'); bg.className = 'fx-bg'; bg.setAttribute('aria-hidden', 'true'); bg.innerHTML = '<i class="fx-lens"></i>'; root.prepend(bg);
const lens = bg.firstChild; let lx = mx, ly = my, half = 280;
const measure = () => { half = lens.offsetWidth / 2 || 280; }; measure(); addEventListener('resize', measure);
const wave = (x, y) => { if (reduce) return; const w = D.createElement('i'); w.className = 'fx-wave'; w.style.left = x + 'px'; w.style.top = y + 'px'; bg.append(w); w.addEventListener('animationend', () => w.remove()); };
root.addEventListener('pointerdown', e => { if (!e.target.closest('input,textarea,select')) { point(e.clientX, e.clientY); wave(e.clientX, e.clientY); } }, { passive: true });

/* ---------- scroll progress + cursor ring ---------- */
const prog = D.createElement('div'); prog.className = 'fx-prog'; prog.setAttribute('aria-hidden', 'true'); root.append(prog);
const cur = fine && !reduce ? D.body.appendChild(Object.assign(D.createElement('div'), { className: 'fx-cur' })) : null;
let cx = mx, cy = my;
if (cur) {
  const HOT = 'a,button,summary,input,textarea,select,label,.card,.landing-plan-card,[role="button"]';
  D.addEventListener('mouseover', e => cur.classList.toggle('big', !!e.target.closest?.(HOT)), { passive: true });
  addEventListener('mousedown', () => cur.classList.add('down')); addEventListener('mouseup', () => cur.classList.remove('down'));
  D.addEventListener('mouseleave', () => cur.classList.remove('on'));
}

/* ---------- magnetic buttons (mouse) ---------- */
let mag = null, mtx = 0, mty = 0, mcx = 0, mcy = 0;
if (fine && !reduce) root.addEventListener('pointermove', e => {
  const b = e.target.closest?.('.b,.l-logo,.l-pill');
  if (b !== mag) { if (mag) mag.style.translate = ''; mag = b; mcx = mcy = 0; }
  if (!b) return; const r = b.getBoundingClientRect(); mtx = (e.clientX - r.left - r.width / 2) * .22; mty = (e.clientY - r.top - r.height / 2) * .35;
}, { passive: true });

/* ---------- button inner glow: follows the pointer, flashes on tap ---------- */
qa('.b', root).forEach(b => b.insertAdjacentHTML('afterbegin', '<span class="fx-glow" aria-hidden="true"></span>'));
const glowAt = (b, e) => { const r = b.getBoundingClientRect(); b.style.setProperty('--gx', e.clientX - r.left + 'px'); b.style.setProperty('--gy', e.clientY - r.top + 'px'); };
root.addEventListener('pointermove', e => { const b = e.target.closest?.('.b'); if (b) glowAt(b, e); }, { passive: true });
root.addEventListener('pointerdown', e => { const b = e.target.closest?.('.b'); if (!b) return; glowAt(b, e); if (e.pointerType !== 'mouse') { b.classList.add('fx-glow-on'); setTimeout(() => b.classList.remove('fx-glow-on'), 700); } }, { passive: true });

/* ---------- button ripple (mouse and touch) ---------- */
root.addEventListener('pointerdown', e => {
  const b = e.target.closest?.('.b'); if (!b || reduce) return; const r = b.getBoundingClientRect(), s = D.createElement('span');
  s.className = 'fx-rip'; s.style.left = e.clientX - r.left + 'px'; s.style.top = e.clientY - r.top + 'px'; b.append(s); s.addEventListener('animationend', () => s.remove());
}, { passive: true });

/* ---------- hero: light beam falling onto the window, rim light, floating 3D cards ---------- */
const heroVis = D.querySelector('.l-hero-vis'), heroWin = $('hero-win');
if (heroVis && heroWin) {
  heroVis.parentElement.insertAdjacentHTML('afterbegin', '<div class="fx-beam" aria-hidden="true"><i class="bm-smoke s1"></i><i class="bm-smoke s2"></i><i class="bm-smoke s3"></i><i class="bm-halo"></i><i class="bm-core"></i><i class="bm-flare"></i><i class="bm-grain"></i></div>');
  $('hero-cta-primary')?.classList.add('fx-hot');
  const beam = heroVis.parentElement.querySelector('.fx-beam');
  const fit = () => { beam.style.height = heroVis.offsetTop + 4 + 'px'; beam.style.left = heroVis.offsetLeft + 'px'; beam.style.width = heroVis.offsetWidth + 'px'; };
  fit(); addEventListener('resize', fit); addEventListener('load', fit); setTimeout(fit, 800);
  heroWin.insertAdjacentHTML('afterbegin', '<i class="fx-rim" aria-hidden="true"></i>');
  heroVis.insertAdjacentHTML('beforeend', '<div class="fx-float fa" aria-hidden="true"><div class="fx-fc"><b>Renegotiate supplier contracts</b><p class="fx-tags"><span class="t1">High</span><span class="t2">Finance</span><span class="t3">Risk</span></p><div class="fx-ring"><svg viewBox="0 0 20 20"><circle cx="10" cy="10" r="7"/><circle class="p" cx="10" cy="10" r="7"/></svg>72% evidence found</div><div class="fx-foot"><span class="fx-av"><i>A</i><i>S</i><i>C</i></span><small>3 sources</small></div></div></div>'
    + '<div class="fx-float fb" aria-hidden="true"><div class="fx-fc"><b>Cortex is working</b><ul class="fx-check"><li style="--i:0">Understand</li><li style="--i:1">Retrieve</li><li style="--i:2">Research</li><li style="--i:3">Synthesize</li></ul></div></div>');
}

/* ---------- blueprint ghost UI behind sections; the lens lights them smoothly ---------- */
const card = (t, a, b, p, s) => [`<b>${t}</b><p><span>${a}</span><span>${b}</span></p><em>◔ ${p}%</em><footer><span>${s}</span><span>2 · 6</span></footer>`, ''];
const list = rows => [rows.map((r, i) => `<span style="--i:${i}">${r}</span>`).join(''), 'gl'];
const GHOSTS = {
  answers: [[card('Stakeholder briefing', 'Medium', 'Strategy', 50, 'Policies.pdf'), 'left:-70px;top:64%'], [list(['Upload Q3 report', 'Ask about margin', 'Share the brief']), 'right:-40px;top:8%']],
  evidence: [[list(['Index contracts', 'Tag by department', 'Verify citations']), 'left:-50px;top:10%'], [card('Supplier cost audit', 'High', 'Finance', 82, 'Supplier-Costs.pdf'), 'right:-80px;top:70%']],
  briefs: [[card('Price increase model', 'Low', 'Sales', 35, 'Q3-Report.pdf'), 'right:-60px;top:12%']],
  trust: [[list(['Isolated index', 'Hashed passwords', 'Sessions expire']), 'right:-30px;top:58%']],
  faq: [[card('Competitor pricing scan', 'Medium', 'Research', 64, 'Market-Notes.pdf'), 'left:-80px;top:30%']],
};
const ghostsOn = new Set();
const gio = 'IntersectionObserver' in window ? new IntersectionObserver(es => es.forEach(e => e.isIntersecting ? ghostsOn.add(e.target.__fx) : ghostsOn.delete(e.target.__fx))) : null;
Object.entries(GHOSTS).forEach(([id, items]) => {
  const sec = $(id); if (!sec) return; const box = D.createElement('div'); box.className = 'fx-ghosts'; box.setAttribute('aria-hidden', 'true');
  items.forEach(([[html, cls], pos]) => { const el = D.createElement('div'); el.className = 'fx-gh ' + cls; el.style.cssText = pos; el.innerHTML = html; el.__fx = { el, g: 0 }; box.append(el); gio?.observe(el); });
  sec.prepend(box);
});

/* ---------- one frame loop for lens, ghosts, hero parallax, cursor, magnet, progress ---------- */
let wanderT = 0;
function loop(t) {
  requestAnimationFrame(loop); if (!live() || D.hidden) { if (cur) cur.classList.remove('on'); return; }
  const idle = t - moved > 2600;
  let tx = mx, ty = my;
  if (!fine && idle) { wanderT += .006; tx = innerWidth * (.5 + .38 * Math.sin(wanderT * 1.3)); ty = innerHeight * (.45 + .3 * Math.sin(wanderT * .9 + 1)); }
  lx = lerp(lx, tx, reduce ? 1 : .18); ly = lerp(ly, ty, reduce ? 1 : .18);
  const lit = !reduce && (!fine || t - moved < 4000);
  if (ghostsOn.size) {
    const rs = [...ghostsOn].map(o => [o, o.el.getBoundingClientRect()]);
    rs.forEach(([o, r]) => {
      const d = Math.hypot(r.left + r.width / 2 - lx, r.top + r.height / 2 - ly);
      o.g = lerp(o.g, lit ? clamp(1 - d / 620) ** 1.6 : 0, .16);
      o.el.style.setProperty('--g', o.g.toFixed(3));
      o.el.classList.toggle('lit', o.g > .45);
    });
  }
  if (heroVis && !reduce) { heroVis.parentElement.style.setProperty('--px', (lx / innerWidth * 2 - 1).toFixed(3)); heroVis.parentElement.style.setProperty('--py', (ly / innerHeight * 2 - 1).toFixed(3)); }
  const ox = lx - half, oy = ly - half;
  lens.style.transform = `translate3d(${ox.toFixed(1)}px,${oy.toFixed(1)}px,0)`;
  lens.style.backgroundPosition = `${-ox - 28}px ${-oy - 28}px,${-ox}px ${-oy}px,${-ox}px ${-oy}px,0 0`;
  lens.classList.toggle('on', !reduce && (!fine || t - moved < 4000));
  if (cur) { cx = lerp(cx, mx, .22); cy = lerp(cy, my, .22); cur.style.transform = `translate3d(${cx.toFixed(1)}px,${cy.toFixed(1)}px,0)`; cur.classList.toggle('on', t - moved < 4000); }
  if (mag) { mcx = lerp(mcx, mtx, .18); mcy = lerp(mcy, mty, .18); mag.style.translate = `${mcx.toFixed(2)}px ${mcy.toFixed(2)}px`; }
  const max = H.scrollHeight - innerHeight; prog.style.transform = `scaleX(${max > 0 ? (scrollY / max).toFixed(4) : 0})`;
}
requestAnimationFrame(loop);
root.addEventListener('pointerleave', () => { if (mag) mag.style.translate = ''; mag = null; });

/* ---------- headlines flip up word by word when revealed ---------- */
qa('.l-root h2').forEach(h => {
  if (h.children.length || !h.closest('.reveal') && !h.classList.contains('reveal')) return;
  const txt = h.textContent.trim(); h.setAttribute('aria-label', txt); if (h.classList.contains('reveal')) h.classList.add('fx-split');
  h.innerHTML = txt.split(/\s+/).map((wd, i) => `<span class="fx-w" aria-hidden="true"><i style="--i:${i}"></i></span>`).join(' ');
  txt.split(/\s+/).forEach((wd, i) => { h.querySelectorAll('.fx-w>i')[i].textContent = wd; });
});

/* ---------- scroll-linked depth: hero copy recedes, hero window flattens ---------- */
const copy = D.querySelector('.l-hero-copy'), win = $('hero-win'), vis = win?.closest('.l-hero-vis');
let tick = false, readied = false;
function frame() {
  tick = false; if (!live() || reduce) return; const vh = innerHeight;
  if (copy) { const p = clamp(scrollY / (vh * .75)); copy.style.transform = p ? `translate3d(0,${(-p * 60).toFixed(1)}px,0) scale(${(1 - p * .06).toFixed(3)})` : ''; copy.style.opacity = p ? (1 - p * .9).toFixed(3) : ''; }
  if (vis) {
    const p = clamp((vh - vis.getBoundingClientRect().top) / (vh * .8));
    win.style.setProperty('--sx', ((1 - p) * 20).toFixed(2) + 'deg'); win.style.setProperty('--ss', (.93 + p * .07).toFixed(3)); vis.parentElement.style.setProperty('--au', p.toFixed(3));
    if (!readied && vis.classList.contains('visible')) { readied = true; setTimeout(() => vis.classList.add('fx-ready'), 1700); }
  }
}
const onScroll = () => { if (!tick) { tick = true; requestAnimationFrame(frame); } };
addEventListener('scroll', onScroll, { passive: true }); addEventListener('resize', onScroll); frame(); setTimeout(frame, 600);

/* ---------- 3D tilt + light edge on cards (mouse) ---------- */
const TILT = '.card,.landing-plan-card,.doc,.room';
if (fine && !reduce) {
  let c0 = null, raf = 0, px = 0, py = 0;
  const release = c => { c.style.transform = ''; c.classList.remove('fx-tilt'); };
  const apply = () => { raf = 0; if (!c0) return; const r = c0.getBoundingClientRect(), x = (px - r.left) / r.width - .5, y = (py - r.top) / r.height - .5, m = r.width > 640 ? 3 : 8;
    c0.style.setProperty('--mx', px - r.left + 'px'); c0.style.setProperty('--my', py - r.top + 'px');
    c0.style.transitionDelay = '0s'; c0.classList.add('fx-tilt'); c0.style.transform = `perspective(1000px) rotateX(${(-y * m).toFixed(2)}deg) rotateY(${(x * m).toFixed(2)}deg) translate3d(0,-4px,0)`; };
  root.addEventListener('pointermove', e => {
    if (e.pointerType !== 'mouse') return; let c = e.target.closest?.(TILT);
    if (c && c.classList.contains('reveal') && !c.classList.contains('visible')) c = null;
    if (c !== c0) { if (c0) release(c0); c0 = c; } if (!c) return; px = e.clientX; py = e.clientY; if (!raf) raf = requestAnimationFrame(apply);
  }, { passive: true });
  root.addEventListener('pointerleave', () => { if (c0) release(c0); c0 = null; });
}

/* ---------- touch: light up the card in the middle of the screen ---------- */
if (!fine && 'IntersectionObserver' in window) {
  const io = new IntersectionObserver(es => es.forEach(e => e.target.classList.toggle('fx-in', e.isIntersecting)), { rootMargin: '-32% 0px -32% 0px' });
  const seen = new WeakSet(), scan = () => qa('.card,.landing-plan-card', root).forEach(c => { if (!seen.has(c)) { seen.add(c); io.observe(c); } });
  scan(); new MutationObserver(scan).observe($('landing-plans') || root, { childList: true });
}

/* ---------- smooth wheel scrolling (mouse wheels only; trackpads and touch stay native) ---------- */
if (fine && !reduce) {
  let target = 0, y = 0, run = false;
  const stop = () => { run = false; };
  const scrollable = n => { for (; n && n !== D.body && n !== H; n = n.parentElement) { if (n.scrollHeight > n.clientHeight + 1) { const o = getComputedStyle(n).overflowY; if (o === 'auto' || o === 'scroll') return true; } } return false; };
  const step = () => { if (!run) return; y += (target - y) * .13; if (Math.abs(target - y) < .6) { y = target; run = false; } scrollTo({ top: y, behavior: 'instant' }); if (run) requestAnimationFrame(step); };
  addEventListener('wheel', e => {
    if (!live() || e.ctrlKey || e.defaultPrevented || e.deltaX || H.style.overflow === 'hidden') return;
    const dy = e.deltaMode === 1 ? e.deltaY * 36 : e.deltaMode === 2 ? e.deltaY * innerHeight : e.deltaY;
    if (e.deltaMode === 0 && Math.abs(dy) < 50) return;
    if (scrollable(e.target)) return;
    e.preventDefault(); if (!run) { target = y = scrollY; }
    target = clamp(target + dy, 0, H.scrollHeight - innerHeight);
    if (!run) { run = true; requestAnimationFrame(step); }
  }, { passive: false });
  ['pointerdown', 'keydown', 'touchstart'].forEach(t => addEventListener(t, stop, { passive: true }));
  D.addEventListener('click', e => { if (e.target.closest?.('a[href^="#"]')) stop(); }, true);
}
})();