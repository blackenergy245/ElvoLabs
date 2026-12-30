/* ==========================================================================
   ELVOLABS — OPTIONAL SUBTLE INTERFACE SOUND ENGINE
   - Disabled by default. Never autoplays.
   - Remembers user preference in localStorage ('elvo_sound_enabled').
   - Synthesizes delicate, muted acoustic feedback via Web Audio API.
   - Completely silent when disabled. Never fires on scroll.
   ========================================================================== */
(() => {
  'use strict';

  const KEY = 'elvo_sound_enabled';
  let enabled = localStorage.getItem(KEY) === '1';
  let ctx = null;
  let lastPlay = 0;

  function ensureContext() {
    if (!enabled) return null;
    if (!ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      try { ctx = new AC(); } catch { return null; }
    }
    if (ctx.state === 'suspended') {
      try { ctx.resume(); } catch {}
    }
    return ctx;
  }

  function tone(freq, duration = 0.09, gainPeak = 0.018, slideTo = null, delay = 0) {
    if (!enabled) return;
    const nowMs = performance.now();
    if (delay === 0 && nowMs - lastPlay < 45) return; // avoid repetitive clutter
    if (delay === 0) lastPlay = nowMs;
    const ac = ensureContext();
    if (!ac) return;

    const t = ac.currentTime + delay;
    const osc = ac.createOscillator();
    const gain = ac.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(freq, t);
    if (slideTo) osc.frequency.exponentialRampToValueAtTime(slideTo, t + duration);

    gain.gain.setValueAtTime(0.0001, t);
    gain.gain.linearRampToValueAtTime(gainPeak, t + 0.01);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + duration);

    osc.connect(gain);
    gain.connect(ac.destination);
    osc.start(t);
    osc.stop(t + duration + 0.02);
  }

  const Sound = {
    isEnabled: () => enabled,
    setEnabled(val) {
      enabled = Boolean(val);
      localStorage.setItem(KEY, enabled ? '1' : '0');
      syncButtons();
      if (enabled) tone(523.25, 0.14, 0.018, 659.25);
    },
    toggle() {
      this.setEnabled(!enabled);
      return enabled;
    },
    tap() { tone(440, 0.065, 0.012, 392); },
    nav() { tone(392, 0.09, 0.013, 440); },
    confirm() {
      tone(523.25, 0.14, 0.016, null, 0);
      tone(659.25, 0.22, 0.016, null, 0.075);
    },
    notice() { tone(329.63, 0.14, 0.014, 293.66); },
  };

  function syncButtons() {
    document.querySelectorAll('[data-sound-toggle]').forEach((btn) => {
      btn.setAttribute('aria-pressed', String(enabled));
      btn.setAttribute('aria-label', enabled ? 'Disable subtle interface sounds' : 'Enable subtle interface sounds');
      const lbl = btn.querySelector('.sound-label');
      if (lbl) lbl.textContent = enabled ? 'Sound On' : 'Sound Off';
      else btn.textContent = enabled ? 'Sound On' : 'Sound Off';
    });
  }

  window.ElvoSound = Sound;

  document.addEventListener('DOMContentLoaded', () => {
    syncButtons();
    document.addEventListener('click', (e) => {
      const toggle = e.target.closest?.('[data-sound-toggle]');
      if (toggle) {
        Sound.toggle();
        return;
      }
      if (!enabled) return;
      if (e.target.closest?.('.sc-nav-item, .tab-btn, .nav-link, .acc-toggle')) {
        Sound.nav();
      } else if (e.target.closest?.('button, .btn')) {
        Sound.tap();
      }
    });
  });
})();
