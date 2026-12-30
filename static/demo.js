/* CARBON OS · DEMO VIDEO — makes the "Watch demo" button open the 3-minute product video */
(() => {
'use strict';
  const ensureCss = (file, marker) => new Promise(res => {
    const ok = () => getComputedStyle(document.documentElement).getPropertyValue(marker).trim() === '1';
    if (ok()) return res(true);
    const done = () => res(ok());
    if (!document.querySelector('link[href*="' + file + '"]')) { const l = document.createElement('link'); l.rel = 'stylesheet'; l.href = '/static/' + file + '?v=7'; l.onload = done; l.onerror = () => res(false); document.head.append(l); }
    else setTimeout(done, 400);
  });
const boot = () => {
const D = document, $ = id => D.getElementById(id);
let btn = $('hero-cta-secondary'); if (!btn) return;
btn.replaceWith(btn.cloneNode(true)); btn = $('hero-cta-secondary'); // drops the old "coming soon" handler
const modal = D.createElement('div'); modal.className = 'demo-modal'; modal.setAttribute('role', 'dialog'); modal.setAttribute('aria-modal', 'true'); modal.setAttribute('aria-label', 'Carbon OS product demo video');
modal.innerHTML = '<div class="demo-back"></div><div class="demo-box"><div class="demo-top"><b>CARBON OS · PRODUCT DEMO</b><span>3 MIN 47 SEC</span><i class="sp"></i><button type="button" id="demo-fs" aria-label="Full screen">⛶</button><button type="button" id="demo-x" aria-label="Close demo">✕</button></div>' +
  '<div class="demo-frame"><iframe title="Carbon OS product demo" allow="autoplay; fullscreen; encrypted-media" loading="lazy"></iframe>' +
  '<div class="demo-end" id="demo-end"><h3>Ready to <em>decide with evidence?</em></h3><div class="row"><button type="button" class="btn btn-primary btn-large" id="demo-start">Start free <span>→</span></button><button type="button" class="btn btn-secondary btn-large" id="demo-replay">↺ Replay</button></div></div></div>' +
  '<div class="demo-rotate">Tip: rotate your phone sideways or tap ⛶ for the best view.</div></div>';
D.body.append(modal);
const frame = modal.querySelector('iframe'), end = $('demo-end'); let prev = null;
const send = m => { try { frame.contentWindow.postMessage(m, location.origin); } catch { } };
function open() {
  prev = D.activeElement; end.classList.remove('show'); frame.src = '/static/demo.html?embed=1'; D.documentElement.classList.add('demo-open');
  modal.classList.add('open'); frame.addEventListener('load', () => setTimeout(() => send('carbon-demo-play'), 350), { once: true }); setTimeout(() => $('demo-x').focus(), 80);
  window.__fxSfx?.whoosh?.();
}
function close() {
  if (!modal.classList.contains('open')) return; send('carbon-demo-stop'); modal.classList.remove('open'); D.documentElement.classList.remove('demo-open');
  if (D.fullscreenElement) D.exitFullscreen?.(); setTimeout(() => { frame.removeAttribute('src'); }, 500); prev?.focus?.();
}
btn.addEventListener('click', open);
$('demo-x').addEventListener('click', close); modal.querySelector('.demo-back').addEventListener('click', close);
addEventListener('keydown', e => { if (e.key === 'Escape') close(); if (e.key === 'Tab' && modal.classList.contains('open')) { const f = [...modal.querySelectorAll('button')].filter(b => b.offsetParent); const i = f.indexOf(D.activeElement); if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); } else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); } } });
$('demo-fs').addEventListener('click', async () => { try { if (D.fullscreenElement) await D.exitFullscreen(); else { await modal.requestFullscreen(); screen.orientation?.lock?.('landscape').catch(() => { }); } } catch { } });
addEventListener('message', e => { if (e.origin === location.origin && e.data === 'carbon-demo-end') end.classList.add('show'); });
$('demo-replay').addEventListener('click', () => { end.classList.remove('show'); frame.src = '/static/demo.html?embed=1'; frame.addEventListener('load', () => setTimeout(() => send('carbon-demo-play'), 350), { once: true }); });
$('demo-start').addEventListener('click', () => { close(); setTimeout(() => $('hero-cta-primary')?.click(), 350); });
};
ensureCss('demo.css', '--democss').then(ok => { if (ok) boot(); });
})();