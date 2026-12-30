/* CARBON OS · SITE — landing interactions + a soft sound layer. Everything is optional and fails soft. */
(() => {
'use strict';
const D = document, $ = id => D.getElementById(id), qa = (s, r = D) => [...r.querySelectorAll(s)];
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const fine = matchMedia('(hover:hover) and (pointer:fine)').matches;
const root = $('landing-screen'); if (!root) return;
const live = () => !root.classList.contains('hidden');

/* ---------- SOUND: soft glassy bells + airy swishes (starts after the first tap/click) ---------- */
let ac, master, wet, noise, armed = false, muted = localStorage.getItem('carbon_mute') === '1', lastHover = 0;
const NOTES = [1, 1.122, 1.26, 1.498, 1.682];
addEventListener('pointerdown', () => { armed = true; }, { once: true, passive: true });
addEventListener('keydown', () => { armed = true; }, { once: true, passive: true });
function ctx() {
  if (!armed) return null;
  if (!ac) {
    try {
      ac = new (window.AudioContext || window.webkitAudioContext)(); const comp = ac.createDynamicsCompressor(); comp.threshold.value = -22; comp.ratio.value = 4;
      master = ac.createGain(); master.gain.value = muted ? 0 : .7; master.connect(comp); comp.connect(ac.destination);
      const len = ac.sampleRate * 1.6 | 0, ir = ac.createBuffer(2, len, ac.sampleRate); for (let c = 0; c < 2; c++) { const d = ir.getChannelData(c); for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 3.4); }
      const rev = ac.createConvolver(); rev.buffer = ir; wet = ac.createGain(); wet.gain.value = .34; wet.connect(rev); rev.connect(master);
      const n = ac.sampleRate * 2 | 0; noise = ac.createBuffer(1, n, ac.sampleRate); const nd = noise.getChannelData(0); for (let i = 0; i < n; i++) nd[i] = Math.random() * 2 - 1;
    } catch { return null; }
  }
  if (ac.state === 'suspended') ac.resume(); return ac;
}
const out = (g, send) => { g.connect(master); if (send) { const s = ac.createGain(); s.gain.value = send; g.connect(s); s.connect(wet); } };
function bell(f, d = .5, v = .02, delay = 0, send = .5) {
  if (muted || !ctx()) return; const t = ac.currentTime + delay, c = ac.createOscillator(), m = ac.createOscillator(), mg = ac.createGain(), g = ac.createGain();
  c.frequency.value = f; m.frequency.value = f * 2.76; mg.gain.setValueAtTime(f * 1.3, t); mg.gain.exponentialRampToValueAtTime(.01, t + d * .55);
  g.gain.setValueAtTime(.0001, t); g.gain.exponentialRampToValueAtTime(v, t + .012); g.gain.exponentialRampToValueAtTime(.0001, t + d);
  m.connect(mg); mg.connect(c.frequency); c.connect(g); out(g, send); c.start(t); m.start(t); c.stop(t + d + .05); m.stop(t + d + .05);
}
function air(d, f0, f1, v) {
  if (muted || !ctx()) return; const t = ac.currentTime, s = ac.createBufferSource(), f = ac.createBiquadFilter(), g = ac.createGain();
  s.buffer = noise; f.type = 'bandpass'; f.Q.value = .8; f.frequency.setValueAtTime(f0, t); f.frequency.exponentialRampToValueAtTime(f1, t + d);
  g.gain.setValueAtTime(.0001, t); g.gain.exponentialRampToValueAtTime(v, t + d * .45); g.gain.exponentialRampToValueAtTime(.0001, t + d); s.connect(f); f.connect(g); out(g, .3); s.start(t, Math.random()); s.stop(t + d + .02);
}
const sfx = {
  hover() { const n = performance.now(); if (n - lastHover < 90) return; lastHover = n; bell(1760 * NOTES[Math.random() * 5 | 0], .3, .005, 0, .5); },
  click() { bell(660, .45, .016); bell(990, .4, .01, .03); },
  whoosh() { air(.55, 340, 1700, .028); },
  pop() { bell(880, .35, .018); },
  tick() { bell(2400 + Math.random() * 300, .12, .004, 0, .2); },
  boot() { [293.66, 440, 587.33, 880].forEach((f, i) => bell(f, 1, .02, i * .09)); },
};
window.__fxSfx = sfx;
const pill = D.createElement('button'); pill.id = 'fx-sound'; pill.type = 'button'; pill.setAttribute('aria-label', 'Toggle sound'); pill.innerHTML = '<i><b></b><b></b><b></b></i><span></span>'; D.body.append(pill);
const paint = () => { pill.classList.toggle('off', muted); pill.querySelector('span').textContent = muted ? 'SOUND OFF' : 'SOUND ON'; pill.setAttribute('aria-pressed', String(!muted)); if (master) master.gain.setTargetAtTime(muted ? 0 : .7, ac.currentTime, .05); };
pill.addEventListener('click', e => { e.stopPropagation(); armed = true; muted = !muted; localStorage.setItem('carbon_mute', muted ? '1' : '0'); ctx(); paint(); if (!muted) { sfx.boot(); } });
paint();
const HOT = 'a,button,summary,.card,.who,.win-side span,.marq-track span';
let lastHot = null;
D.addEventListener('mouseover', e => { if (!fine) return; const h = e.target.closest?.(HOT); if (h && h !== lastHot) sfx.hover(); lastHot = h; });
D.addEventListener('click', e => { if (e.target.closest?.('button,a[href],summary')) sfx.click(); }, true);
// soft musical detent while scrolling the landing page
let lastY = scrollY, acc = 0, lastT = 0;
addEventListener('scroll', () => { if (!live()) return; const y = scrollY, d = Math.abs(y - lastY); lastY = y; acc += d; if (acc > 150) { acc = 0; const n = performance.now(); if (n - lastT > 70) { lastT = n; bell(1250 * NOTES[Math.floor(y / 150) % 5], .16, clamp(.003 + d / 2400, .003, .008), 0, .35); } } }, { passive: true });

/* ---------- nav: dropdowns + mobile menu ---------- */
const menu = $('l-menu'), burger = $('nav-mobile-toggle'), dds = qa('.l-dd');
const closeDD = except => dds.forEach(d => { if (d !== except) { d.classList.remove('open'); d.querySelector('.l-dd-btn')?.setAttribute('aria-expanded', 'false'); } });
dds.forEach(d => { const b = d.querySelector('.l-dd-btn'); b.addEventListener('click', e => { e.stopPropagation(); const on = !d.classList.contains('open'); closeDD(d); d.classList.toggle('open', on); b.setAttribute('aria-expanded', String(on)); if (on) sfx.whoosh(); }); });
D.addEventListener('click', e => { if (!e.target.closest('.l-dd')) closeDD(); });
addEventListener('keydown', e => { if (e.key === 'Escape') { closeDD(); setMenu(false); } });
function setMenu(on) { if (!menu) return; menu.classList.toggle('open', on); burger?.setAttribute('aria-expanded', String(on)); burger?.setAttribute('aria-label', on ? 'Close menu' : 'Open menu'); D.documentElement.style.overflow = on && matchMedia('(max-width:900px)').matches ? 'hidden' : ''; if (on) sfx.whoosh(); }
burger?.addEventListener('click', () => setMenu(!menu.classList.contains('open')));
menu?.addEventListener('click', e => { if (e.target.closest('a[href^="#"], a[target], [data-demo]')) { setMenu(false); closeDD(); } });
$('nav-signup-m')?.addEventListener('click', () => { setMenu(false); $('nav-signup')?.click(); });
addEventListener('resize', () => { if (innerWidth > 900) setMenu(false); });

/* ---------- reveal (backup for app.js's observer) + stagger ---------- */
qa('.l-feats,.l-3,.l-4,.l-plans,.bento,.faq,.room-grid').forEach(g => [...g.children].forEach((c, i) => c.style.setProperty('--d', (i * .08).toFixed(2) + 's')));
if ('IntersectionObserver' in window) { const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add('visible'); io.unobserve(e.target); } }), { threshold: .12, rootMargin: '0px 0px -6% 0px' }); qa('.reveal', root).forEach(el => io.observe(el)); }
else qa('.reveal', root).forEach(el => el.classList.add('visible'));

/* ---------- spotlight on cards, tilt on the hero window ---------- */
if (fine) {
  let raf = 0, tx = 0, ty = 0, el = null;
  root.addEventListener('pointermove', e => { const c = e.target.closest?.('.spot'); if (c) { const r = c.getBoundingClientRect(); c.style.setProperty('--mx', (e.clientX - r.left) + 'px'); c.style.setProperty('--my', (e.clientY - r.top) + 'px'); } }, { passive: true });
  const win = $('hero-win'), vis = win?.closest('.l-hero-vis');
  if (win && !reduce) vis.addEventListener('pointermove', e => { const r = vis.getBoundingClientRect(); tx = ((e.clientX - r.left) / r.width - .5) * 5; ty = ((e.clientY - r.top) / r.height - .5) * -4; if (!raf) raf = requestAnimationFrame(() => { raf = 0; win.style.setProperty('--wy', tx.toFixed(2) + 'deg'); win.style.setProperty('--wx', ty.toFixed(2) + 'deg'); }); }, { passive: true });
  if (win) vis.addEventListener('pointerleave', () => { win.style.setProperty('--wx', '0deg'); win.style.setProperty('--wy', '0deg'); });
}

/* ---------- typed demos (hero answer + brief) ---------- */
function typeOnView(id) {
  const el = $(id); if (!el) return; const full = el.dataset.text; if (reduce || !('IntersectionObserver' in window)) return;
  el.textContent = full.slice(0, 1); el.style.minHeight = el.offsetHeight + 'px';
  new IntersectionObserver((es, o) => { if (!es[0].isIntersecting) return; o.disconnect(); let i = 0; const step = () => { i = Math.min(full.length, i + 2); el.textContent = full.slice(0, i); if (i % 8 === 0) sfx.tick(); if (i < full.length) setTimeout(step, 22); }; setTimeout(step, id === 'hero-typed' ? 1200 : 250); }, { threshold: .5 }).observe(el);
}

/* ---------- pricing: always show plans, even if the pricing API is unreachable ---------- */
function fallbackPlans() {
  const g = $('landing-plans'); if (!g || g.querySelector('.landing-plan-card')) return;
  const P = [['Basic', '○', 'FREE', 'Free', ['Knowledge base: upload your PDFs', 'AI business assistant with sources', 'Query history'], 0], ['Pro', '✳', 'PAID', 'Contact for pricing', ['Everything in Basic', 'External web research', 'Competitor and market intelligence', 'Emailed research reports'], 1], ['Business', '◇', 'PAID', 'Contact for pricing', ['Everything in Pro', 'Financial, risk and performance modules', 'Customer insights and executive reports', 'Strategic advisor'], 0]];
  g.innerHTML = P.map(p => `<div class="landing-plan-card ${p[5] ? 'featured' : ''}">${p[5] ? '<div class="featured-ribbon">MOST POPULAR</div>' : ''}<div class="plan-top"><div class="plan-symbol">${p[1]}</div><span class="plan-tag">${p[2]}</span></div><h3>${p[0]}</h3><div class="landing-plan-price">${p[3]}</div><ul>${p[4].map(b => `<li>✓ ${b}</li>`).join('')}</ul>${p[0] === 'Basic' ? '<button class="btn btn-secondary full" data-fb="start">Start free →</button>' : `<a class="btn ${p[5] ? 'btn-primary' : 'btn-secondary'} full" href="https://wa.me/923341352535?text=${encodeURIComponent('Hello, I am interested in subscribing to the ' + p[0] + ' plan of Carbon OS. Please provide payment instructions.')}" target="_blank" rel="noopener">Get ${p[0]} →</a>`}</div>`).join('');
  g.querySelector('[data-fb="start"]')?.addEventListener('click', () => $('hero-cta-primary')?.click());
}
setTimeout(fallbackPlans, 3500); setTimeout(fallbackPlans, 9000);
typeOnView('hero-typed'); typeOnView('doc-typed');
})();
