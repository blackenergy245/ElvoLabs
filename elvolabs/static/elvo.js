/* ElvoLabs Shared Runtime — API client, peaceful scroll reveals, toasts, confirmation modal */
(() => {
  'use strict';

  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function escapeHtml(v) {
    return String(v ?? '')
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function formatDate(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? String(iso) : d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
  }
  function formatDateTime(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? String(iso) : d.toLocaleString(undefined, { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  }

  function toast(message, type = 'info', duration = 4200) {
    let root = document.getElementById('toast-root');
    if (!root) {
      root = document.createElement('div');
      root.id = 'toast-root';
      root.className = 'toast-container';
      root.setAttribute('aria-live', 'polite');
      document.body.appendChild(root);
    }
    const el = document.createElement('div');
    el.className = `toast ${type}`;
    el.textContent = message;
    root.appendChild(el);
    if (window.ElvoSound?.isEnabled()) {
      if (type === 'success') window.ElvoSound.confirm();
      else if (type === 'error') window.ElvoSound.notice();
    }
    setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 260); }, duration);
  }

  function celebrate(title, subtitle, ctaText = 'Open Workspace →', ctaHref = null) {
    let ov = document.getElementById('confirm-modal');
    if (!ov) {
      ov = document.createElement('div');
      ov.id = 'confirm-modal';
      ov.className = 'modal-backdrop';
      ov.innerHTML = `
        <div class="modal-panel" style="text-align:center;max-width:440px">
          <span class="eyebrow accent" style="margin-bottom:10px">Activated</span>
          <h2 id="cm-title" style="margin:6px 0 10px;font-family:var(--font-serif);font-size:28px;font-weight:400"></h2>
          <p id="cm-sub" style="margin:0 0 24px;color:var(--ink-soft);font-size:14.5px;line-height:1.6"></p>
          <div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap">
            <a id="cm-cta" class="btn btn-primary" href="#"></a>
            <button type="button" class="btn btn-ghost" id="cm-close">Stay Here</button>
          </div>
        </div>`;
      document.body.appendChild(ov);
      ov.querySelector('#cm-close').addEventListener('click', () => ov.classList.remove('open'));
      ov.addEventListener('click', (e) => { if (e.target === ov) ov.classList.remove('open'); });
    }
    ov.querySelector('#cm-title').textContent = title;
    ov.querySelector('#cm-sub').textContent = subtitle;
    const cta = ov.querySelector('#cm-cta');
    if (ctaHref) { cta.classList.remove('hidden'); cta.textContent = ctaText; cta.href = ctaHref; }
    else cta.classList.add('hidden');
    if (window.ElvoSound?.isEnabled()) window.ElvoSound.confirm();
    requestAnimationFrame(() => ov.classList.add('open'));
  }

  async function api(url, options = {}) {
    const headers = new Headers(options.headers || {});
    const token = localStorage.getItem('elvolabs_token');
    if (token && !headers.has('Authorization')) headers.set('Authorization', `Bearer ${token}`);
    if (options.body && !(options.body instanceof FormData) && typeof options.body === 'object') {
      headers.set('Content-Type', 'application/json');
      options.body = JSON.stringify(options.body);
    } else if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }
    const res = await fetch(url, { ...options, headers, credentials: 'include', cache: 'no-store' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const msg = typeof data.detail === 'string'
        ? data.detail
        : (data.detail && typeof data.detail === 'object' && data.detail.message)
          ? data.detail.message
          : data.message || `Request failed (${res.status})`;
      const err = new Error(msg);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  function setBusy(btn, busy, label = 'Working...') {
    if (!btn) return;
    if (!btn.dataset.origHtml) btn.dataset.origHtml = btn.innerHTML;
    btn.disabled = busy;
    btn.innerHTML = busy ? `<span class="spinner"></span> ${escapeHtml(label)}` : btn.dataset.origHtml;
  }

  async function logout(redirect = '/login') {
    try { await api('/api/elvolabs/auth/logout', { method: 'POST' }); } catch {}
    localStorage.removeItem('elvolabs_token');
    localStorage.removeItem('carbon_token');
    window.location.href = redirect;
  }

  function badgeHtml(status, cancelAtPeriodEnd = false) {
    const s = String(status || 'inactive').toLowerCase();
    if (s === 'active' && cancelAtPeriodEnd) {
      return '<span class="badge badge-cancel">Cancels at period end</span>';
    }
    const cls = s === 'active' ? 'badge-active'
      : s === 'pending' ? 'badge-pending'
      : (s === 'expired' || s === 'revoked' || s === 'failed') ? `badge-${s}`
      : 'badge-inactive';
    return `<span class="badge ${cls}">${escapeHtml(s)}</span>`;
  }

  function initChrome() {
    const nav = document.querySelector('.elvo-nav');
    const rail = document.querySelector('.scroll-rail');
    const onScroll = () => {
      const y = window.scrollY;
      if (nav) nav.classList.toggle('scrolled', y > 18);
      if (rail) {
        const h = document.documentElement.scrollHeight - window.innerHeight;
        rail.style.width = h > 0 ? `${Math.min(100, (y / h) * 100)}%` : '0%';
      }
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();
  }

  function initReveals() {
    // Re-entrant: only observe .reveal elements not yet revealed, so callers
    // can invoke this again after injecting new markup (e.g. dashboard hub).
    const els = [...document.querySelectorAll('.reveal')].filter(el => !el.classList.contains('visible'));
    if (!els.length) return;
    if (reduceMotion) { els.forEach(el => el.classList.add('visible')); return; }

    if (window.gsap && window.ScrollTrigger) {
      window.gsap.registerPlugin(window.ScrollTrigger);
      els.forEach((el) => {
        window.gsap.fromTo(
          el,
          { opacity: 0, y: 20 },
          {
            opacity: 1, y: 0, duration: 0.78, ease: 'power2.out',
            onStart: () => el.classList.add('visible'),
            scrollTrigger: { trigger: el, start: 'top 90%', once: true },
          }
        );
      });
      document.querySelectorAll('[data-parallax]').forEach((node) => {
        const amt = Number(node.dataset.parallax || 28);
        window.gsap.to(node, {
          y: amt, ease: 'none',
          scrollTrigger: { trigger: node, start: 'top bottom', end: 'bottom top', scrub: 1.1 },
        });
      });
      return;
    }

    if (!('IntersectionObserver' in window)) { els.forEach(el => el.classList.add('visible')); return; }
    const io = new IntersectionObserver((entries) => {
      entries.forEach(e => {
        if (e.isIntersecting) { e.target.classList.add('visible'); io.unobserve(e.target); }
      });
    }, { threshold: 0.1, rootMargin: '0px 0px -3% 0px' });
    els.forEach(el => io.observe(el));
  }

  function initMobileNav() {
    const toggle = document.getElementById('nav-toggle');
    const links = document.getElementById('nav-links');
    if (!toggle || !links) return;
    toggle.addEventListener('click', () => {
      const open = links.classList.toggle('open');
      toggle.classList.toggle('open', open);
      toggle.setAttribute('aria-expanded', String(open));
    });
    links.addEventListener('click', (e) => {
      if (e.target.closest('a')) { links.classList.remove('open'); toggle.classList.remove('open'); }
    });
  }

  function initPasswordToggles() {
    document.querySelectorAll('.pw-eye').forEach(btn => {
      btn.addEventListener('click', () => {
        const input = document.getElementById(btn.dataset.target);
        if (!input) return;
        const show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        btn.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
        btn.innerHTML = show
          ? '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M3 3l18 18M10.6 5.1A10.7 10.7 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4.2M6.6 6.6A17 17 0 0 0 2 12s3.6 7 10 7a10 10 0 0 0 4.4-1"/></svg>'
          : '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
      });
    });
  }

  window.Elvo = { api, toast, celebrate, setBusy, logout, escapeHtml, formatDate, formatDateTime, badgeHtml, initReveals };

  document.addEventListener('DOMContentLoaded', () => {
    initChrome();
    initReveals();
    initMobileNav();
    initPasswordToggles();
  });
})();
