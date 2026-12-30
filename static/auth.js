/* CARBON OS · AUTH PLUS — show / hide password button. Self-contained (styles are injected below), so it works even
   if no extra stylesheet is linked. Loads after app.js. */
(() => {
'use strict';
const D = document;
const CSS = `
.pw-wrap{position:relative;display:block;width:100%}
.pw-wrap>input{width:100%;padding-right:54px!important;box-sizing:border-box}
.pw-eye{position:absolute;right:7px;top:50%;transform:translateY(-50%);width:40px;height:40px;padding:0;margin:0;display:grid;place-items:center;border:0;border-radius:12px;background:transparent;color:#8e9ab0;cursor:pointer;line-height:0;-webkit-tap-highlight-color:transparent;transition:color .25s,background .25s,transform .2s}
.pw-eye:hover{color:var(--acc,#9af2cf);background:rgba(154,242,207,.12)}
.pw-eye:active{transform:translateY(-50%) scale(.9)}
.pw-eye:focus-visible{outline:2px solid var(--acc,#9af2cf);outline-offset:1px}
.pw-eye[aria-pressed="true"]{color:var(--acc,#9af2cf)}
.pw-eye svg{width:20px;height:20px;display:block;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.pw-eye .off{display:none}.pw-eye[aria-pressed="true"] .on{display:none}.pw-eye[aria-pressed="true"] .off{display:block}`;
if (!D.getElementById('auth-plus-css')) { const s = D.createElement('style'); s.id = 'auth-plus-css'; s.textContent = CSS; D.head.append(s); }
const EYE = '<svg class="on" viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg><svg class="off" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3l18 18"/><path d="M10.6 5.1A10.7 10.7 0 0 1 12 5c6.4 0 10 7 10 7a17.5 17.5 0 0 1-3.2 4.2M6.6 6.6A17.4 17.4 0 0 0 2 12s3.6 7 10 7a10 10 0 0 0 4.4-1"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>';
function addEye(inp) {
  if (inp.closest('.pw-wrap')) return;
  const w = D.createElement('span'); w.className = 'pw-wrap'; inp.before(w); w.append(inp);
  const b = D.createElement('button'); b.type = 'button'; b.className = 'pw-eye'; b.setAttribute('aria-label', 'Show password'); b.setAttribute('aria-pressed', 'false'); b.innerHTML = EYE;
  b.addEventListener('click', () => {
    const show = inp.type === 'password'; inp.type = show ? 'text' : 'password';
    b.setAttribute('aria-pressed', String(show)); b.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
    inp.focus({ preventScroll: true }); try { inp.setSelectionRange(inp.value.length, inp.value.length); } catch { }
  });
  w.append(b);
}
const scan = () => D.querySelectorAll('.auth-panel input[type="password"]').forEach(addEye);
scan();
// re-hide the password whenever the sign-in / create-account panel is closed, so it is never left visible
new MutationObserver(scan).observe(D.body, { childList: true, subtree: true });
D.addEventListener('click', e => { if (e.target.closest('.auth-tabs button, [data-auth-mode], #auth-close')) D.querySelectorAll('.pw-eye[aria-pressed="true"]').forEach(b => b.click()); }, true);
})();