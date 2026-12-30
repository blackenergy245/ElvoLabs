const API = '/api';

let token = localStorage.getItem('carbon_token') || '';
let currentUser = null;
let toastTimer = null;
let billingCheckTimer = null;

const $ = id => document.getElementById(id);

// =====================================================================
// LIQUID GLASS SOUND ENGINE & UTILS
// =====================================================================
const AudioContext = window.AudioContext || window.webkitAudioContext;
let audioCtx;

function playTick() {
  try {
    if (!audioCtx) audioCtx = new AudioContext();
    if (audioCtx.state === 'suspended') audioCtx.resume();
    
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.connect(gain);
    gain.connect(audioCtx.destination);
    
    osc.type = 'sine';
    osc.frequency.setValueAtTime(1200, audioCtx.currentTime);
    osc.frequency.exponentialRampToValueAtTime(800, audioCtx.currentTime + 0.05);
    
    gain.gain.setValueAtTime(0.03, audioCtx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 0.05);
    
    osc.start();
    osc.stop(audioCtx.currentTime + 0.05);
  } catch (e) { /* Audio Context restricted without interaction */ }
}

document.addEventListener('click', (e) => {
  if (e.target.closest('button') || e.target.closest('.nav-item')) {
    playTick();
  }
});

// Close mobile sidebar when clicking outside
document.body.addEventListener('click', (e) => {
  const sidebar = document.getElementById('sidebar');
  if (sidebar && sidebar.classList.contains('open') && !e.target.closest('#sidebar') && !e.target.closest('#sidebar-open')) {
    sidebar.classList.remove('open');
  }
});

function showToast(message, error = false) {
  const el = $('toast');
  if (!el) return;
  el.textContent = message;
  el.className = `toast show${error ? ' error' : ''}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.className = 'toast'; }, 3600);
}

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const response = await fetch(API + path, { ...options, headers, cache: 'no-store' });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof data.detail === 'string'
      ? data.detail
      : Array.isArray(data.detail)
        ? data.detail.map(i => i.msg || 'Invalid request').join('; ')
        : data.message || `Request failed (${response.status})`;
    if (response.status === 401 && token) logout(false);
    throw new Error(detail);
  }
  return data;
}

function setBusy(button, busy, label = 'Working...') {
  if (!button) return;
  if (!button.dataset.original) button.dataset.original = button.innerHTML;
  button.disabled = busy;
  button.innerHTML = busy ? `<span class="spinner"></span> ${label}` : button.dataset.original;
}

function normalizePlan(plan) {
  const v = String(plan || 'Basic').trim().toLowerCase();
  if (v === 'pro') return 'Pro';
  if (v === 'business') return 'Business';
  return 'Basic';
}

function planRank(plan) {
  return { Basic: 0, Pro: 1, Business: 2 }[normalizePlan(plan)] ?? 0;
}

function hasPlan(minPlan) {
  return planRank(currentUser?.plan) >= planRank(minPlan);
}

function isPaidPlan(plan = currentUser?.plan) {
  return ['Pro', 'Business'].includes(normalizePlan(plan));
}

function setAuthMode(mode) {
  document.querySelectorAll('.auth-tab').forEach(b =>
    b.classList.toggle('active', b.dataset.mode === mode));
  $('login-form')?.classList.toggle('hidden', mode !== 'login');
  $('register-form')?.classList.toggle('hidden', mode !== 'register');
}

document.querySelectorAll('.auth-tab').forEach(b =>
  b.addEventListener('click', () => setAuthMode(b.dataset.mode)));

// =====================================================================
// AUTHENTICATION
// =====================================================================
$('login-btn')?.addEventListener('click', async () => {
  if (!$('login-terms')?.checked) {
    showToast('Please agree to the Terms and Privacy Policy.', true);
    return;
  }
  const btn = $('login-btn');
  setBusy(btn, true, 'Signing in...');
  try {
    const data = await api('/auth/login', {
      method: 'POST',
      body: JSON.stringify({
        email: $('login-email').value.trim().toLowerCase(),
        password: $('login-password').value
      })
    });
    token = data.token;
    localStorage.setItem('carbon_token', token);
    currentUser = data.user;
    await enterApp();
    showToast('Welcome back. Your workspace is ready.');
  } catch (e) { showToast(e.message, true); }
  finally { setBusy(btn, false); }
});

$('register-btn')?.addEventListener('click', async () => {
  if (!$('register-terms')?.checked) {
    showToast('Please agree to the Terms and Privacy Policy.', true);
    return;
  }
  const btn = $('register-btn');
  setBusy(btn, true, 'Creating workspace...');
  try {
    const data = await api('/auth/register', {
      method: 'POST',
      body: JSON.stringify({
        business_name: $('register-business').value.trim(),
        email: $('register-email').value.trim().toLowerCase(),
        password: $('register-password').value
      })
    });
    token = data.token;
    localStorage.setItem('carbon_token', token);
    currentUser = data.user;
    await enterApp();
    showToast('Workspace created. Welcome to Carbon OS.');
  } catch (e) { showToast(e.message, true); }
  finally { setBusy(btn, false); }
});

$('login-password')?.addEventListener('keydown', e => { if (e.key === 'Enter') $('login-btn')?.click(); });
$('register-password')?.addEventListener('keydown', e => { if (e.key === 'Enter') $('register-btn')?.click(); });

function logout(show = true) {
  token = '';
  currentUser = null;
  localStorage.removeItem('carbon_token');
  document.body.classList.remove('plan-basic', 'plan-pro', 'plan-business');
  const badge = $('plan-tier-badge');
  if (badge) { badge.textContent = ''; badge.classList.add('hidden'); }
  $('app-screen')?.classList.add('hidden');
  $('landing-screen')?.classList.remove('hidden');
  $('auth-screen')?.classList.add('hidden');
  if (show) showToast('You have signed out.');
}

$('logout-btn')?.addEventListener('click', () => logout());

// =====================================================================
// APP NAVIGATION & INITIALIZATION
// =====================================================================
async function enterApp() {
  $('landing-screen')?.classList.add('hidden');
  $('auth-screen')?.classList.add('hidden');
  const data = await api('/me');
  if (!data?.user) throw new Error('Could not load account.');
  currentUser = data.user;
  renderUser();
  $('app-screen')?.classList.remove('hidden');
  
  if ($('today-date')) {
    $('today-date').textContent = new Date().toLocaleDateString(undefined, {
      month: 'short', day: 'numeric', year: 'numeric'
    }).toUpperCase();
  }
  await Promise.allSettled([refreshDocuments(), refreshHistory()]);
  return true;
}

function applyPlanTheme(plan) {
  const body = document.body;
  body.classList.remove('plan-basic', 'plan-pro', 'plan-business');
  const n = normalizePlan(plan).toLowerCase();
  if (n === 'pro') body.classList.add('plan-pro');
  else if (n === 'business') body.classList.add('plan-business');
  else body.classList.add('plan-basic');
  const badge = $('plan-tier-badge');
  if (badge) {
    if (n === 'pro') { badge.textContent = 'PRO'; badge.classList.remove('hidden'); }
    else if (n === 'business') { badge.textContent = 'BUSINESS'; badge.classList.remove('hidden'); }
    else { badge.textContent = ''; badge.classList.add('hidden'); }
  }
}

function revealAdminUI() {
  const isAdmin = currentUser?.role === 'admin';
  $('nav-admin')?.classList.toggle('hidden', !isAdmin);
}

function renderUser() {
  if (!currentUser) return;
  const business = currentUser.business_name || 'Your business';
  const plan = normalizePlan(currentUser.plan);
  currentUser.plan = plan;
  applyPlanTheme(plan);
  revealAdminUI();

  if ($('sidebar-business')) $('sidebar-business').textContent = business;
  if ($('workspace-avatar')) $('workspace-avatar').textContent = business.slice(0, 1).toUpperCase();
  if ($('user-email')) $('user-email').textContent = currentUser.email;
  if ($('user-avatar')) $('user-avatar').textContent = (currentUser.email || 'U').slice(0, 1).toUpperCase();
  if ($('user-plan')) $('user-plan').textContent = `${plan} plan`;
  if ($('metric-plan')) $('metric-plan').textContent = plan;
  if ($('metric-queries')) $('metric-queries').textContent = currentUser.usage?.queries_this_month ?? currentUser.queries_count ?? 0;

  const reportPanel = $('research-report-panel');
  if (reportPanel) reportPanel.classList.toggle('hidden', !isPaidPlan());

  // Plan-gated nav
  document.querySelectorAll('.peak-nav').forEach(nav => {
    const min = nav.dataset.minPlan;
    const unlocked = hasPlan(min);
    nav.classList.toggle('locked', !unlocked);
    nav.title = unlocked ? '' : `Requires ${min} plan`;
  });

  document.querySelectorAll('[data-plan-card]').forEach(card => {
    const cardPlan = normalizePlan(card.dataset.planCard);
    const active = cardPlan === plan;
    card.classList.toggle('selected-plan', active);
    const button = card.querySelector('.plan-select');
    if (button) {
      button.textContent = active ? 'Current plan ✓' : `Choose ${card.dataset.planCard}`;
      button.classList.toggle('btn-primary', cardPlan === 'Pro' && !active);
      button.classList.toggle('btn-secondary', cardPlan !== 'Pro' || active);
    }
  });

  if ($('upload-limit')) $('upload-limit').textContent = currentUser.limits?.upload_mb ?? 10;
}

async function refreshMeStats() {
  const data = await api('/me');
  if (!data?.user) throw new Error('The server did not return your account.');
  currentUser = data.user;
  renderUser();
  return currentUser;
}

// NAVIGATION
function navigate(view) {
  const valid = ['overview','knowledge','assistant','history','plans','competitors','market','financial','risk','performance','customer','exec','advisor','admin'];
  if (!valid.includes(view)) return;

  // Plan gate
  const navBtn = document.querySelector(`.nav-item[data-view="${view}"]`);
  if (navBtn && navBtn.classList.contains('peak-nav')) {
    const min = navBtn.dataset.minPlan;
    if (!hasPlan(min)) {
      showToast(`${view.charAt(0).toUpperCase() + view.slice(1)} requires the ${min} plan. Upgrade in Plans & usage.`, true);
      navigate('plans');
      return;
    }
  }

  document.querySelectorAll('.view').forEach(el => el.classList.add('hidden'));
  $(`view-${view}`)?.classList.remove('hidden');
  document.querySelectorAll('.nav-item').forEach(el => {
    el.classList.toggle('active', el.dataset.view === view);
  });

  const names = {
    overview: 'Overview', knowledge: 'Knowledge base',
    assistant: 'AI business assistant', history: 'Query history',
    plans: 'Plans & usage', competitors: 'Competitor intelligence',
    market: 'Market research', financial: 'Financial intelligence',
    risk: 'Risk & scenarios', performance: 'Performance analytics',
    customer: 'Customer insights', exec: 'Executive reports',
    advisor: 'Strategic advisor', admin: 'Admin console'
  };
  if ($('page-title')) $('page-title').textContent = names[view] || view;
  $('sidebar')?.classList.remove('open');
  window.scrollTo({ top: 0, behavior: 'smooth' });
  if (view === 'assistant') setTimeout(() => $('question-input')?.focus(), 100);
  if (view === 'plans') { refreshMeStats().catch(() => {}); renderPlans().catch(e => showToast(e.message, true)); }
  if (view === 'admin') renderAdmin().catch(e => showToast(e.message, true));
  if (view === 'competitors') loadCompetitors().catch(() => {});
  if (view === 'market') loadMarketResearch().catch(() => {});
  if (view === 'financial') loadFinancialSnapshots().catch(() => {});
  if (view === 'risk') loadRiskScenarios().catch(() => {});
  if (view === 'performance') loadMetrics().catch(() => {});
  if (view === 'customer') loadCustomerInsights().catch(() => {});
  if (view === 'exec') loadExecReports().catch(() => {});
  if (view === 'advisor') loadAdvisorHistory().catch(() => {});
}

document.querySelectorAll('[data-view]').forEach(el =>
  el.addEventListener('click', () => navigate(el.dataset.view)));
document.querySelectorAll('[data-goto]').forEach(el =>
  el.addEventListener('click', () => navigate(el.dataset.goto)));
$('top-ask')?.addEventListener('click', () => navigate('assistant'));
$('sidebar-open')?.addEventListener('click', () => $('sidebar')?.classList.add('open'));
$('sidebar-close')?.addEventListener('click', () => $('sidebar')?.classList.remove('open'));

// HELPERS
function escapeHtml(v) {
  return String(v ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[c]);
}

function formatDate(value) {
  if (!value) return '';
  const d = new Date(String(value).replace(' ', 'T') + 'Z');
  return isNaN(d) ? value : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

function money(n) {
  if (n === null || n === undefined) return '—';
  return Number(n).toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function pct(n) {
  if (n === null || n === undefined) return '—';
  const v = Number(n);
  return (v >= 0 ? '+' : '') + v.toFixed(2) + '%';
}

// =====================================================================
// DOCUMENTS
// =====================================================================
async function refreshDocuments() {
  try {
    const data = await api('/documents');
    const docs = data.documents || [];
    if ($('nav-doc-count')) $('nav-doc-count').textContent = docs.length;
    if ($('metric-docs')) $('metric-docs').textContent = docs.length;
    if ($('kb-doc-count')) $('kb-doc-count').textContent = `${docs.length} document${docs.length === 1 ? '' : 's'}`;
    if ($('context-docs')) $('context-docs').textContent = docs.length;
    if ($('document-list-count')) $('document-list-count').textContent = `${docs.length} file${docs.length === 1 ? '' : 's'}`;
    const chunks = docs.reduce((t, d) => t + (d.chunk_count || 0), 0);
    if ($('metric-chunks')) $('metric-chunks').textContent = chunks;
    if ($('kb-chunk-count')) $('kb-chunk-count').textContent = `${chunks} chunk${chunks === 1 ? '' : 's'}`;
    if ($('context-meter-fill')) $('context-meter-fill').style.width = `${Math.min(100, docs.length * 12)}%`;
    if ($('context-note')) {
      $('context-note').textContent = docs.length
        ? `${chunks} searchable chunks are ready for retrieval.`
        : 'Upload PDFs to build your company context.';
    }
    if ($('document-list')) {
      $('document-list').innerHTML = docs.length
        ? docs.map(d => `
          <div class="document-row">
            <div class="pdf-icon">PDF</div>
            <div class="doc-info">
              <b title="${escapeHtml(d.filename)}">${escapeHtml(d.filename)}</b>
              <span>${escapeHtml(d.category)} · ${d.page_count} pages · ${d.chunk_count} chunks · ${formatDate(d.created_at)}</span>
            </div>
            <span class="doc-badge">INDEXED</span>
            <button class="delete-doc" data-delete-doc="${escapeHtml(d.id)}" title="Remove">Remove</button>
          </div>`).join('')
        : `<div class="empty-state"><div>▤</div><b>Your knowledge base starts here</b><span>Uploaded PDFs will appear here.</span></div>`;
    }
    document.querySelectorAll('[data-delete-doc]').forEach(b =>
      b.addEventListener('click', () => deleteDocument(b.dataset.deleteDoc, b)));
  } catch (e) { showToast(e.message, true); }
}

async function deleteDocument(id, button) {
  if (!confirm('Remove this document from your knowledge base?')) return;
  button.disabled = true;
  try {
    const data = await api(`/documents/${encodeURIComponent(id)}`, { method: 'DELETE' });
    showToast(data.message || 'Document removed.');
    await refreshDocuments();
  } catch (e) { showToast(e.message, true); }
  finally { button.disabled = false; }
}

// FILE UPLOADS
const drop = $('drop-zone');
const fileInput = $('file-input');
$('browse-files')?.addEventListener('click', () => fileInput?.click());
drop?.addEventListener('click', e => {
  if (e.target.id !== 'browse-files' && e.target.tagName !== 'BUTTON') fileInput?.click();
});
fileInput?.addEventListener('change', () => { uploadFiles([...fileInput.files]); fileInput.value = ''; });
['dragenter','dragover'].forEach(n => drop?.addEventListener(n, e => { e.preventDefault(); drop.classList.add('dragover'); }));
['dragleave','drop'].forEach(n => drop?.addEventListener(n, e => { e.preventDefault(); drop.classList.remove('dragover'); }));
drop?.addEventListener('drop', e => uploadFiles([...e.dataTransfer.files]));

async function uploadFiles(files) {
  if (!files.length) return;
  for (const file of files) {
    const item = document.createElement('div');
    item.className = 'queue-item';
    item.innerHTML = `<span>${escapeHtml(file.name)}</span><small>Uploading…</small>`;
    $('upload-queue')?.prepend(item);
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      item.classList.add('error');
      item.querySelector('small').textContent = 'PDF only';
      continue;
    }
    const form = new FormData();
    form.append('file', file);
    form.append('category', $('upload-category')?.value || 'Company documents');
    try {
      const result = await api('/documents/upload', { method: 'POST', body: form });
      item.querySelector('small').textContent = `Indexed · ${result.document?.chunks ?? 0} chunks`;
      showToast(`${file.name} indexed.`);
      await refreshDocuments();
    } catch (e) {
      item.classList.add('error');
      item.querySelector('small').textContent = 'Failed';
      item.title = e.message;
      showToast(`${file.name}: ${e.message}`, true);
    }
  }
}

// =====================================================================
// CHAT & ASSISTANT
// =====================================================================
function addMessage(role, text, sources = [], meta = '') {
  document.querySelector('.assistant-welcome')?.remove();
  const row = document.createElement('div');
  row.className = `message ${role}`;
  const avatar = role === 'assistant' ? '✳' : escapeHtml((currentUser?.email || 'U').slice(0, 1).toUpperCase());
  const sourceHtml = sources?.length
    ? `<div class="message-sources">${sources.map(s => `
        <span class="source-chip">▤ ${escapeHtml(s.filename || 'Source')}${s.page ? ` · p.${escapeHtml(s.page)}` : ''}</span>
      `).join('')}</div>`
    : '';
  row.innerHTML = `
    <div class="message-avatar">${avatar}</div>
    <div class="message-body">
      <div class="message-meta">${role === 'assistant' ? 'CARBON INTELLIGENCE' : 'YOU'}${meta ? ` · ${escapeHtml(meta)}` : ''}</div>
      <div class="message-bubble">${escapeHtml(text)}</div>
      ${sourceHtml}
    </div>`;
  $('chat-messages')?.appendChild(row);
  if ($('chat-messages')) $('chat-messages').scrollTop = $('chat-messages').scrollHeight;
  return row;
}

$('query-form')?.addEventListener('submit', async e => {
  e.preventDefault();
  const question = $('question-input').value.trim();
  if (question.length < 3) return;
  addMessage('user', question);
  $('question-input').value = '';
  $('send-query').disabled = true;
  const thinking = document.createElement('div');
  thinking.className = 'message-thinking';
  thinking.textContent = 'Carbon is retrieving company context and preparing an answer…';
  $('chat-messages')?.appendChild(thinking);
  try {
    const data = await api('/query', {
      method: 'POST',
      body: JSON.stringify({ question, use_research: Boolean($('use-research')?.checked) })
    });
    thinking.remove();
    addMessage('assistant', data.answer, data.sources, data.department);
    showToast('Answer ready.');
    await refreshMeStats();
  } catch (e) {
    thinking.remove();
    addMessage('assistant', `I couldn't complete this query. ${e.message}`);
    showToast(e.message, true);
  } finally {
    $('send-query').disabled = false;
    $('question-input')?.focus();
  }
});

$('question-input')?.addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('query-form')?.requestSubmit(); }
});

function bindPromptButtons() {
  document.querySelectorAll('[data-prompt]').forEach(b => {
    b.onclick = () => { $('question-input').value = b.dataset.prompt; $('question-input').focus(); };
  });
}
bindPromptButtons();

$('clear-chat')?.addEventListener('click', () => {
  if (!$('chat-messages')) return;
  $('chat-messages').innerHTML = `
    <div class="assistant-welcome">
      <div class="welcome-orb"><div class="brand-mark large"><span></span><span></span><span></span></div></div>
      <h2>What are we solving today?</h2>
      <p>I'll use your company knowledge to help answer the question.</p>
      <div class="prompt-suggestions">
        <button data-prompt="Summarize the most important policies in my company documents."><span>▤</span> Summarize company policies <b>↗</b></button>
        <button data-prompt="What information is missing from my current business knowledge base?"><span>⌕</span> Find knowledge gaps <b>↗</b></button>
        <button data-prompt="Help me evaluate a business decision using the available company evidence."><span>↗</span> Evaluate a business decision <b>↗</b></button>
      </div>
    </div>`;
  bindPromptButtons();
});

// EMAIL REPORT
$('email-research-report')?.addEventListener('click', async () => {
  const button = $('email-research-report');
  const status = $('report-status');
  const question = $('report-question')?.value.trim() || '';
  if (!token || !currentUser) { showToast('Please sign in first.', true); return; }
  try { await refreshMeStats(); }
  catch { showToast('Could not verify plan. Try again.', true); return; }
  if (!isPaidPlan()) {
    if (status) status.textContent = 'Email research reports require Pro or Business.';
    showToast('Upgrade to Pro or Business.', true);
    return;
  }
  if (question.length < 3) {
    if (status) status.textContent = 'Enter at least 3 characters.';
    $('report-question')?.focus();
    return;
  }
  if (status) status.textContent = `Generating for ${currentUser.email}…`;
  setBusy(button, true, 'Generating...');
  try {
    const data = await api('/reports/email', { method: 'POST', body: JSON.stringify({ question }) });
    if (status) status.textContent = data.message || 'Report sent.';
    showToast(data.message || 'Report sent.');
    $('report-question').value = '';
  } catch (e) {
    if (status) status.textContent = `Failed: ${e.message}`;
    showToast(e.message, true);
  } finally { setBusy(button, false); }
});

// =====================================================================
// SUBSCRIPTION & PRICING SYSTEM
// =====================================================================
let PRICING = null;

async function loadPricing() {
  if (PRICING) return PRICING;
  try { PRICING = await api('/pricing'); }
  catch { PRICING = null; }
  return PRICING;
}

function openWhatsApp(planName, kind = 'subscribe') {
  if (!PRICING?.whatsapp_number) {
    showToast('WhatsApp contact is not configured. Ask your admin to set it.', true);
    return;
  }
  const verb = kind === 'renew' ? 'renewing' : 'subscribing to';
  const msg = `Hello, I am interested in ${verb} the ${planName} plan of CarbonOS. Please provide payment instructions.`;
  const url = `https://wa.me/${PRICING.whatsapp_number}?text=${encodeURIComponent(msg)}`;
  window.open(url, '_blank', 'noopener');
}

function paidPlanBullets(name, limits) {
  const b = [];
  if (name !== 'Basic') b.push('Everything in ' + (name === 'Business' ? 'Pro' : 'Basic'));
  if (limits.queries_per_month) b.push(`${limits.queries_per_month} questions / month`);
  if (limits.documents) b.push(`${limits.documents} PDF documents`);
  if (limits.upload_mb) b.push(`${limits.upload_mb} MB per PDF`);
  if (limits.external_research) b.push('External research');
  if (name === 'Pro') b.push('Competitor & market intelligence');
  if (name === 'Business') b.push('Financial, risk, performance & advisor modules');
  return b;
}

async function renderPlans() {
  const p = await loadPricing();
  const grid = $('plans-grid');
  if (!grid || !p) return;

  const sub = await api('/me/subscription').catch(() => null);
  const currentPlan = currentUser?.plan || 'Basic';
  const activeSub = sub?.subscription?.status === 'active' ? sub.subscription : null;

  const banner = $('plan-status-banner');
  if (banner) {
    if (activeSub && activeSub.expires_at) {
      banner.classList.remove('hidden');
      banner.innerHTML = `
        <span class="pulse-dot"></span>
        <div>
          <b>Your ${escapeHtml(currentPlan)} plan is active</b>
          <span>Renews on ${escapeHtml(activeSub.expires_at)} UTC ·
            <a href="#" id="banner-renew">Contact us to renew →</a>
          </span>
        </div>`;
      $('banner-renew')?.addEventListener('click', e => {
        e.preventDefault(); openWhatsApp(currentPlan, 'renew');
      });
    } else if (currentPlan !== 'Basic') {
      banner.classList.remove('hidden');
      banner.innerHTML = `<b>Your ${escapeHtml(currentPlan)} plan has expired.</b>
        <span>Contact us to renew your access.</span>`;
    } else {
      banner.classList.add('hidden');
    }
  }

  const plans = ['Basic', 'Pro', 'Business'];
  grid.innerHTML = plans.map(name => {
    const info = p.plans[name];
    const isCurrent = name === currentPlan;
    const isPaid = name !== 'Basic';
    const bullets = paidPlanBullets(name, info.limits);
    return `
      <div class="plan-card ${name === 'Pro' ? 'featured' : ''} ${isCurrent ? 'selected-plan' : ''}"
           data-plan-card="${name}">
        ${name === 'Pro' ? '<div class="featured-ribbon">POPULAR</div>' : ''}
        <div class="plan-top">
          <div class="plan-symbol ${name.toLowerCase()}-symbol">
            ${name === 'Basic' ? '○' : name === 'Pro' ? '✳' : '◇'}
          </div>
          <span class="plan-tag">${isCurrent ? 'CURRENT PLAN' : 'AVAILABLE'}</span>
        </div>
        <h3>${name}</h3>
        <div class="plan-price">${escapeHtml(info.price_display)}
          <span>per ${p.period_days} days</span></div>
        <div class="plan-divider"></div>
        <ul>${bullets.map(b => `<li>✓ ${escapeHtml(b)}</li>`).join('')}</ul>
        ${isCurrent
          ? `<button class="btn btn-secondary full" disabled>Current plan ✓</button>`
          : isPaid
            ? `<button class="btn ${name === 'Pro' ? 'btn-primary' : 'btn-secondary'} full plan-whatsapp"
                       data-plan="${name}">
                 Contact to Subscribe <span>↗</span>
               </button>`
            : `<button class="btn btn-secondary full" disabled>Free plan</button>`}
      </div>`;
  }).join('');

  grid.querySelectorAll('.plan-whatsapp').forEach(btn => {
    btn.addEventListener('click', () => openWhatsApp(btn.dataset.plan));
  });
}

// HISTORY
async function refreshHistory() {
  try {
    const data = await api('/history');
    const items = data.history || [];
    if (!$('history-list')) return;
    $('history-list').innerHTML = items.length
      ? items.map(item => `
        <div class="history-row">
          <div class="history-symbol">✳</div>
          <div class="history-content">
            <b>${escapeHtml(item.question)}</b>
            <p>${escapeHtml(item.answer)}</p>
            <div class="history-meta">${escapeHtml(item.department)} · ${formatDate(item.created_at)}</div>
          </div>
          <button class="history-open" data-reask="${escapeHtml(item.id)}">Ask again ↗</button>
        </div>`).join('')
      : `<div class="empty-state"><div>◷</div><b>No questions yet</b><span>Your history will appear here.</span></div>`;
    document.querySelectorAll('[data-reask]').forEach(b => {
      b.addEventListener('click', () => {
        const item = items.find(e => String(e.id) === b.dataset.reask);
        if (item) { navigate('assistant'); $('question-input').value = item.question; $('question-input').focus(); }
      });
    });
  } catch (e) { console.warn('History failed:', e.message); }
}

// =====================================================================
// PEAK MODULE 1: COMPETITOR INTELLIGENCE
// =====================================================================
async function loadCompetitors() {
  try {
    const data = await api('/competitors');
    const items = data.competitors || [];
    if ($('competitor-count')) $('competitor-count').textContent = items.length;
    if (!$('competitor-list')) return;
    if (!items.length) {
      $('competitor-list').innerHTML = `<div class="empty-state"><div>⚔</div><b>No competitors yet</b><span>Add one to start tracking.</span></div>`;
      return;
    }
    $('competitor-list').innerHTML = items.map(c => `
      <div class="competitor-row" data-competitor-id="${c.id}">
        <div class="competitor-avatar">${escapeHtml((c.name || '?').slice(0, 1).toUpperCase())}</div>
        <div class="competitor-info">
          <b>${escapeHtml(c.name)}</b>
          <span>${escapeHtml(c.industry || 'No industry')}${c.notes ? ' · ' + escapeHtml(c.notes.slice(0, 60)) : ''}</span>
        </div>
        <button class="delete-doc" data-delete-competitor="${c.id}">Remove</button>
      </div>`).join('');
    document.querySelectorAll('[data-delete-competitor]').forEach(b => {
      b.addEventListener('click', async () => {
        if (!confirm('Remove this competitor?')) return;
        try {
          await api(`/competitors/${b.dataset.deleteCompetitor}`, { method: 'DELETE' });
          showToast('Competitor removed.');
          await loadCompetitors();
        } catch (e) { showToast(e.message, true); }
      });
    });
  } catch (e) { showToast(e.message, true); }
}

$('add-competitor-btn')?.addEventListener('click', async () => {
  const btn = $('add-competitor-btn');
  const name = $('comp-name')?.value.trim();
  if (!name || name.length < 2) { showToast('Enter a competitor name.', true); return; }
  setBusy(btn, true, 'Adding...');
  try {
    await api('/competitors', {
      method: 'POST',
      body: JSON.stringify({
        name,
        industry: $('comp-industry')?.value.trim() || '',
        notes: $('comp-notes')?.value.trim() || ''
      })
    });
    $('comp-name').value = ''; $('comp-industry').value = ''; $('comp-notes').value = '';
    showToast(`${name} added.`);
    await loadCompetitors();
  } catch (e) { showToast(e.message, true); }
  finally { setBusy(btn, false); }
});

$('analyze-competitors-btn')?.addEventListener('click', async () => {
  const btn = $('analyze-competitors-btn');
  const out = $('competitor-analysis-output');
  setBusy(btn, true, 'Analyzing competitors...');
  if (out) out.innerHTML = `<div class="loading-state">Analyzing competitive landscape — this can take 20–40 seconds…</div>`;
  try {
    const data = await api('/competitors/analyze', { method: 'POST', body: JSON.stringify({}) });
    renderCompetitorAnalysis(data.analysis, out);
    showToast('Comparison ready.');
  } catch (e) {
    if (out) out.innerHTML = `<div class="error-state">${escapeHtml(e.message)}</div>`;
    showToast(e.message, true);
  } finally { setBusy(btn, false); }
});

function renderCompetitorAnalysis(a, out) {
  if (!a || !out) return;
  const matrix = a.comparison_matrix || {};
  const dims = matrix.dimensions || [];
  const rows = matrix.scores || [];
  let matrixHtml = '';
  if (dims.length && rows.length) {
    matrixHtml = `
      <div class="peak-section">
        <h4>Comparison matrix</h4>
        <div class="matrix-wrap"><table class="matrix-table">
          <thead><tr><th>Competitor</th>${dims.map(d => `<th>${escapeHtml(d)}</th>`).join('')}</tr></thead>
          <tbody>${rows.map(r => `
            <tr><td>${escapeHtml(r.competitor)}</td>${dims.map(d => {
              const v = (r.scores || {})[d] ?? 0;
              return `<td><span class="score-bar"><span style="width:${(v/5)*100}%"></span></span> ${v}</td>`;
            }).join('')}</tr>`).join('')}
          </tbody>
        </table></div>
      </div>`;
  }
  const swot = a.swot || [];
  const swotHtml = swot.length ? `
    <div class="peak-section">
      <h4>SWOT</h4>
      <div class="swot-grid">${swot.map(s => `
        <div class="swot-card">
          <div class="swot-name">${escapeHtml(s.competitor)}</div>
          <div class="swot-quad"><div class="swot-q s">S</div><ul>${(s.strengths||[]).map(x => `<li>${escapeHtml(x)}</li>`).join('') || '<li class="muted">—</li>'}</ul></div>
          <div class="swot-quad"><div class="swot-q w">W</div><ul>${(s.weaknesses||[]).map(x => `<li>${escapeHtml(x)}</li>`).join('') || '<li class="muted">—</li>'}</ul></div>
          <div class="swot-quad"><div class="swot-q o">O</div><ul>${(s.opportunities||[]).map(x => `<li>${escapeHtml(x)}</li>`).join('') || '<li class="muted">—</li>'}</ul></div>
          <div class="swot-quad"><div class="swot-q t">T</div><ul>${(s.threats||[]).map(x => `<li>${escapeHtml(x)}</li>`).join('') || '<li class="muted">—</li>'}</ul></div>
        </div>`).join('')}
      </div>
    </div>` : '';

  const pos = (a.positioning_comparison||[]).map(p => `
    <div class="positioning-row"><b>${escapeHtml(p.competitor)}</b><p>${escapeHtml(p.positioning)}</p><span class="tag">${escapeHtml(p.differentiator)}</span></div>`).join('');

  out.innerHTML = `
    <div class="panel peak-result-panel">
      <div class="panel-title"><div><h3>Competitive analysis</h3><p>Positioning, pricing, SWOT, and gaps</p></div></div>
      ${pos ? `<div class="peak-section"><h4>Positioning</h4>${pos}</div>` : ''}
      ${matrixHtml}
      ${swotHtml}
      ${(a.market_gaps||[]).length ? `<div class="peak-section"><h4>Market gaps</h4><ul class="bullet-list">${a.market_gaps.map(g => `<li>${escapeHtml(g)}</li>`).join('')}</ul></div>` : ''}
      ${(a.strategic_recommendations||[]).length ? `<div class="peak-section"><h4>Strategic recommendations</h4><ul class="bullet-list">${a.strategic_recommendations.map(r => `<li>${escapeHtml(r)}</li>`).join('')}</ul></div>` : ''}
    </div>`;
}

// =====================================================================
// PEAK MODULE 2: MARKET RESEARCH
// =====================================================================
async function loadMarketResearch() {
  try {
    const data = await api('/market-research');
    const items = data.research || [];
    if (!$('market-list')) return;
    if (!items.length) {
      $('market-list').innerHTML = `<div class="empty-state"><div>⌕</div><b>No research yet</b><span>Run your first above.</span></div>`;
      return;
    }
    $('market-list').innerHTML = items.map(r => `
      <div class="market-row" data-market-id="${r.id}">
        <b>${escapeHtml(r.topic)}</b>
        <span>${escapeHtml(r.industry || '—')} · ${escapeHtml(r.geography || '—')} · ${formatDate(r.created_at)}</span>
      </div>`).join('');
    document.querySelectorAll('[data-market-id]').forEach(el => {
      el.addEventListener('click', () => {
        const item = items.find(i => String(i.id) === el.dataset.marketId);
        if (item) renderMarketFindings(item.findings, `Research: ${item.topic}`);
      });
    });
  } catch (e) { showToast(e.message, true); }
}

$('run-market-btn')?.addEventListener('click', async () => {
  const btn = $('run-market-btn');
  const topic = $('market-topic')?.value.trim() || '';
  if (topic.length < 3) { showToast('Enter a topic (3+ chars).', true); return; }
  setBusy(btn, true, 'Researching market...');
  const out = $('market-output');
  if (out) out.innerHTML = `<div class="loading-state">Running market research — 20–40 seconds…</div>`;
  try {
    const data = await api('/market-research', {
      method: 'POST',
      body: JSON.stringify({
        topic,
        industry: $('market-industry')?.value.trim() || '',
        geography: $('market-geo')?.value.trim() || ''
      })
    });
    renderMarketFindings(data.findings, `Research: ${topic}`);
    await loadMarketResearch();
    showToast('Market research ready.');
  } catch (e) {
    if (out) out.innerHTML = `<div class="error-state">${escapeHtml(e.message)}</div>`;
    showToast(e.message, true);
  } finally { setBusy(btn, false); }
});

function renderMarketFindings(f, title) {
  const out = $('market-output');
  if (!f || !out) return;
  const sections = [];
  if (f.executive_summary) sections.push(`<div class="peak-section"><h4>Executive summary</h4><p>${escapeHtml(f.executive_summary)}</p></div>`);
  if (f.industry_overview) sections.push(`<div class="peak-section"><h4>Industry overview</h4><p>${escapeHtml(f.industry_overview)}</p></div>`);
  if ((f.market_trends||[]).length) sections.push(`<div class="peak-section"><h4>Market trends</h4><ul class="bullet-list">${f.market_trends.map(t => `<li><b>${escapeHtml(t.trend)}</b> — ${escapeHtml(t.evidence)} <span class="tag">${escapeHtml(t.confidence)}</span></li>`).join('')}</ul></div>`);
  if ((f.market_size_estimates||[]).length) sections.push(`<div class="peak-section"><h4>Market size estimates</h4><ul class="bullet-list">${f.market_size_estimates.map(m => `<li><b>${escapeHtml(m.segment)}:</b> ${escapeHtml(m.estimate)} <span class="tag">${escapeHtml(m.label)}</span><br><small>${escapeHtml(m.basis)}</small></li>`).join('')}</ul></div>`);
  if ((f.emerging_opportunities||[]).length) sections.push(`<div class="peak-section"><h4>Emerging opportunities</h4><ul class="bullet-list">${f.emerging_opportunities.map(o => `<li><b>${escapeHtml(o.opportunity)}</b> — ${escapeHtml(o.rationale)}<br><small class="muted">Risk: ${escapeHtml(o.risk)}</small></li>`).join('')}</ul></div>`);
  if (f.entry_feasibility) {
    const ef = f.entry_feasibility;
    sections.push(`<div class="peak-section"><h4>Entry feasibility</h4><p><span class="tag">${escapeHtml(ef.verdict)}</span> <span class="tag">${escapeHtml(ef.confidence)}</span></p>${(ef.conditions||[]).length ? `<ul class="bullet-list">${ef.conditions.map(c => `<li>${escapeHtml(c)}</li>`).join('')}</ul>` : ''}</div>`);
  }
  if ((f.recommended_next_steps||[]).length) sections.push(`<div class="peak-section"><h4>Recommended next steps</h4><ul class="bullet-list">${f.recommended_next_steps.map(s => `<li>${escapeHtml(s)}</li>`).join('')}</ul></div>`);
  out.innerHTML = `<div class="panel peak-result-panel"><div class="panel-title"><div><h3>${escapeHtml(title)}</h3></div></div>${sections.join('')}</div>`;
}

// =====================================================================
// PEAK MODULE 3: FINANCIAL INTELLIGENCE
// =====================================================================
async function loadFinancialSnapshots() {
  try {
    const data = await api('/financial/snapshots');
    const items = data.snapshots || [];
    if (!$('financial-snapshots')) return;
    if (!items.length) {
      $('financial-snapshots').innerHTML = `<div class="empty-state"><div>₨</div><b>No snapshots yet</b><span>Add your first period above.</span></div>`;
      return;
    }
    $('financial-snapshots').innerHTML = items.map(s => {
      const c = s.computed || {};
      return `<div class="fin-row">
        <div><b>${escapeHtml(s.period_label)}</b><span>Revenue ${money(s.revenue)} · Net ${money(c.net_profit)}</span></div>
        <div class="fin-badges">
          <span class="tag">GM ${c.gross_margin_pct != null ? c.gross_margin_pct.toFixed(1) + '%' : '—'}</span>
          <span class="tag">NM ${c.net_margin_pct != null ? c.net_margin_pct.toFixed(1) + '%' : '—'}</span>
        </div>
      </div>`;
    }).join('');
  } catch (e) { showToast(e.message, true); }
}

$('add-snapshot-btn')?.addEventListener('click', async () => {
  const btn = $('add-snapshot-btn');
  setBusy(btn, true, 'Saving...');
  try {
    await api('/financial/snapshot', {
      method: 'POST',
      body: JSON.stringify({
        period_label: $('fin-period')?.value.trim() || 'Current period',
        revenue: parseFloat($('fin-revenue')?.value) || 0,
        cost_of_goods: parseFloat($('fin-cogs')?.value) || 0,
        operating_expenses: parseFloat($('fin-opex')?.value) || 0,
        other_expenses: parseFloat($('fin-other')?.value) || 0,
        cash_on_hand: parseFloat($('fin-cash')?.value) || 0
      })
    });
    ['fin-period','fin-revenue','fin-cogs','fin-opex','fin-other','fin-cash'].forEach(id => { if ($(id)) $(id).value = ''; });
    showToast('Snapshot saved.');
    await loadFinancialSnapshots();
  } catch (e) { showToast(e.message, true); }
  finally { setBusy(btn, false); }
});

$('import-csv-btn')?.addEventListener('click', async () => {
  const btn = $('import-csv-btn');
  const file = $('fin-csv')?.files?.[0];
  if (!file) { showToast('Choose a CSV file.', true); return; }
  setBusy(btn, true, 'Importing...');
  try {
    const form = new FormData();
    form.append('file', file);
    const data = await api('/financial/import-csv', { method: 'POST', body: form });
    showToast(data.message || `Imported ${data.inserted} rows.`);
    await loadFinancialSnapshots();
  } catch (e) { showToast(e.message, true); }
  finally { setBusy(btn, false); }
});

$('financial-insights-btn')?.addEventListener('click', async () => {
  const btn = $('financial-insights-btn');
  setBusy(btn, true, 'Analyzing...');
  const out = $('financial-output');
  if (out) out.innerHTML = `<div class="loading-state">Computing trends and generating narrative…</div>`;
  try {
    const data = await api('/financial/insights');
    renderFinancialInsights(data, out);
    showToast('Financial insights ready.');
  } catch (e) {
    if (out) out.innerHTML = `<div class="error-state">${escapeHtml(e.message)}</div>`;
    showToast(e.message, true);
  } finally { setBusy(btn, false); }
});

function renderFinancialInsights(data, out) {
  if (!data || !out) return;
  const facts = data.trend_facts || [];
  const narrative = data.narrative || {};
  const trendTable = facts.length ? `
    <div class="peak-section"><h4>Trend facts (computed in Python)</h4>
      <div class="matrix-wrap"><table class="matrix-table">
        <thead><tr><th>From</th><th>To</th><th>Revenue Δ</th><th>Opex Δ</th><th>GM Δ</th><th>NM Δ</th></tr></thead>
        <tbody>${facts.map(f => `
          <tr>
            <td>${escapeHtml(f.from)}</td>
            <td>${escapeHtml(f.to)}</td>
            <td class="${f.revenue_change_pct > 0 ? 'good' : f.revenue_change_pct < 0 ? 'bad' : ''}">${pct(f.revenue_change_pct)}</td>
            <td class="${f.opex_change_pct > 0 ? 'bad' : 'good'}">${pct(f.opex_change_pct)}</td>
            <td>${f.gross_margin_delta_pct != null ? (f.gross_margin_delta_pct >= 0 ? '+' : '') + f.gross_margin_delta_pct.toFixed(2) + 'pp' : '—'}</td>
            <td>${f.net_margin_delta_pct != null ? (f.net_margin_delta_pct >= 0 ? '+' : '') + f.net_margin_delta_pct.toFixed(2) + 'pp' : '—'}</td>
          </tr>`).join('')}
        </tbody>
      </table></div>
    </div>` : '';
  out.innerHTML = `
    <div class="panel peak-result-panel">
      <div class="panel-title"><div><h3>Financial insights</h3></div></div>
      ${narrative.headline ? `<div class="peak-section"><h4>Headline</h4><p>${escapeHtml(narrative.headline)}</p></div>` : ''}
      ${trendTable}
      ${(narrative.diagnostics||[]).length ? `<div class="peak-section"><h4>Diagnostics</h4><ul class="bullet-list">${narrative.diagnostics.map(d => `<li>${escapeHtml(d)}</li>`).join('')}</ul></div>` : ''}
      ${(narrative.cfo_questions||[]).length ? `<div class="peak-section"><h4>Questions the CFO should ask</h4><ul class="bullet-list">${narrative.cfo_questions.map(q => `<li>${escapeHtml(q)}</li>`).join('')}</ul></div>` : ''}
    </div>`;
}

// =====================================================================
// PEAK MODULE 4: RISK SCENARIOS
// =====================================================================
async function loadRiskScenarios() {
  try {
    const data = await api('/risk/scenarios');
    const items = data.scenarios || [];
    if (!$('risk-list')) return;
    if (!items.length) {
      $('risk-list').innerHTML = `<div class="empty-state"><div>⚠</div><b>No scenarios yet</b><span>Run your first what-if above.</span></div>`;
      return;
    }
    $('risk-list').innerHTML = items.map(s => `
      <div class="risk-row" data-risk-id="${s.id}">
        <b>${escapeHtml(s.scenario)}</b>
        <span>${formatDate(s.created_at)} · Severity: ${escapeHtml(s.result?.severity || '—')}</span>
      </div>`).join('');
    document.querySelectorAll('[data-risk-id]').forEach(el => {
      el.addEventListener('click', () => {
        const item = items.find(i => String(i.id) === el.dataset.riskId);
        if (item) renderRiskResult(item.result, item.scenario);
      });
    });
  } catch (e) { showToast(e.message, true); }
}

$('run-risk-btn')?.addEventListener('click', async () => {
  const btn = $('run-risk-btn');
  const scenario = $('risk-scenario')?.value.trim() || '';
  if (scenario.length < 3) { showToast('Describe a scenario.', true); return; }
  setBusy(btn, true, 'Simulating...');
  const out = $('risk-output');
  if (out) out.innerHTML = `<div class="loading-state">Simulating scenario…</div>`;
  try {
    const data = await api('/risk/scenario', {
      method: 'POST',
      body: JSON.stringify({ scenario, assumptions: $('risk-assumptions')?.value.trim() || '' })
    });
    renderRiskResult(data.result, scenario);
    await loadRiskScenarios();
    showToast('Scenario complete.');
  } catch (e) {
    if (out) out.innerHTML = `<div class="error-state">${escapeHtml(e.message)}</div>`;
    showToast(e.message, true);
  } finally { setBusy(btn, false); }
});

function renderRiskResult(r, scenario) {
  const out = $('risk-output');
  if (!r || !out) return;
  out.innerHTML = `
    <div class="panel peak-result-panel">
      <div class="panel-title"><div><h3>Scenario: ${escapeHtml(scenario)}</h3><p>${escapeHtml(r.risk_category)} · severity ${escapeHtml(r.severity)}</p></div></div>
      ${r.summary ? `<div class="peak-section"><p>${escapeHtml(r.summary)}</p></div>` : ''}
      ${(r.assumptions_used||[]).length ? `<div class="peak-section"><h4>Assumptions</h4><ul class="bullet-list">${r.assumptions_used.map(a => `<li>${escapeHtml(a)}</li>`).join('')}</ul></div>` : ''}
      ${(r.calculations||[]).length ? `<div class="peak-section"><h4>Calculations</h4><ul class="bullet-list mono">${r.calculations.map(c => `<li>${escapeHtml(c)}</li>`).join('')}</ul></div>` : ''}
      ${(r.impact_areas||[]).length ? `<div class="peak-section"><h4>Impact areas</h4><ul class="bullet-list">${r.impact_areas.map(a => `<li>${escapeHtml(a)}</li>`).join('')}</ul></div>` : ''}
      ${(r.mitigation_recommendations||[]).length ? `<div class="peak-section"><h4>Mitigation</h4><ul class="bullet-list">${r.mitigation_recommendations.map(m => `<li>${escapeHtml(m)}</li>`).join('')}</ul></div>` : ''}
      ${(r.leading_indicators||[]).length ? `<div class="peak-section"><h4>Leading indicators to watch</h4><ul class="bullet-list">${r.leading_indicators.map(l => `<li>${escapeHtml(l)}</li>`).join('')}</ul></div>` : ''}
    </div>`;
}

// =====================================================================
// PEAK MODULE 5: PERFORMANCE METRICS
// =====================================================================
async function loadMetrics() {
  try {
    const data = await api('/metrics');
    const items = data.metrics || [];
    if (!$('metrics-list')) return;
    if (!items.length) {
      $('metrics-list').innerHTML = `<div class="empty-state"><div>◐</div><b>No metrics yet</b><span>Record your first KPI above.</span></div>`;
      return;
    }
    const grouped = {};
    items.forEach(m => { (grouped[m.metric_name] = grouped[m.metric_name] || []).push(m); });
    $('metrics-list').innerHTML = Object.entries(grouped).map(([name, series]) => {
      const latest = series[series.length - 1];
      const prev = latest.previous_value;
      const delta = prev && prev !== 0 ? ((latest.value - prev) / Math.abs(prev)) * 100 : null;
      const cls = delta == null ? '' : delta > 0 ? 'good' : delta < 0 ? 'bad' : '';
      return `<div class="metric-row">
        <div><b>${escapeHtml(name)}</b><span>${escapeHtml(latest.period_label || '')}</span></div>
        <div class="metric-row-value">${money(latest.value)} <span class="${cls}">${delta != null ? pct(delta) : ''}</span></div>
      </div>`;
    }).join('');
  } catch (e) { showToast(e.message, true); }
}

$('add-metric-btn')?.addEventListener('click', async () => {
  const btn = $('add-metric-btn');
  const name = $('metric-name')?.value.trim() || '';
  const value = parseFloat($('metric-value')?.value);
  if (!name || isNaN(value)) { showToast('Name and value are required.', true); return; }
  setBusy(btn, true, 'Saving...');
  try {
    const prevRaw = $('metric-prev')?.value;
    await api('/metrics', {
      method: 'POST',
      body: JSON.stringify({
        metric_name: name,
        value,
        previous_value: prevRaw ? parseFloat(prevRaw) : null,
        period_label: $('metric-period')?.value.trim() || 'Current'
      })
    });
    ['metric-name','metric-value','metric-prev','metric-period'].forEach(id => { if ($(id)) $(id).value = ''; });
    showToast('Metric saved.');
    await loadMetrics();
  } catch (e) { showToast(e.message, true); }
  finally { setBusy(btn, false); }
});

$('metrics-insights-btn')?.addEventListener('click', async () => {
  const btn = $('metrics-insights-btn');
  setBusy(btn, true, 'Analyzing...');
  const out = $('metrics-output');
  if (out) out.innerHTML = `<div class="loading-state">Analyzing metric deltas…</div>`;
  try {
    const data = await api('/metrics/insights');
    const n = data.narrative || {};
    const summary = data.metrics_summary || [];
    out.innerHTML = `
      <div class="panel peak-result-panel">
        <div class="panel-title"><div><h3>Metric insights</h3></div></div>
        ${n.headline ? `<div class="peak-section"><p>${escapeHtml(n.headline)}</p></div>` : ''}
        <div class="peak-section"><h4>Metric summary</h4>
          <div class="matrix-wrap"><table class="matrix-table">
            <thead><tr><th>Metric</th><th>Latest</th><th>Previous</th><th>Δ</th><th>Direction</th></tr></thead>
            <tbody>${summary.map(m => `
              <tr><td>${escapeHtml(m.metric)}</td><td>${money(m.latest_value)}</td><td>${money(m.previous_value)}</td><td>${pct(m.delta_pct)}</td><td>${escapeHtml(m.direction)}</td></tr>`).join('')}
            </tbody>
          </table></div>
        </div>
        ${(n.standouts||[]).length ? `<div class="peak-section"><h4>Standouts</h4><ul class="bullet-list">${n.standouts.map(s => `<li>${escapeHtml(s)}</li>`).join('')}</ul></div>` : ''}
        ${(n.conflicts||[]).length ? `<div class="peak-section"><h4>Conflicts</h4><ul class="bullet-list">${n.conflicts.map(c => `<li>${escapeHtml(c)}</li>`).join('')}</ul></div>` : ''}
        ${(n.hypotheses||[]).length ? `<div class="peak-section"><h4>Hypotheses to test</h4><ul class="bullet-list">${n.hypotheses.map(h => `<li>${escapeHtml(h)}</li>`).join('')}</ul></div>` : ''}
      </div>`;
    showToast('Metric insights ready.');
  } catch (e) {
    if (out) out.innerHTML = `<div class="error-state">${escapeHtml(e.message)}</div>`;
    showToast(e.message, true);
  } finally { setBusy(btn, false); }
});

// =====================================================================
// PEAK MODULE 6: CUSTOMER INSIGHTS
// =====================================================================
async function loadCustomerInsights() {
  try {
    const data = await api('/customer-insights');
    const items = data.insights || [];
    if (!$('customer-list')) return;
    if (!items.length) {
      $('customer-list').innerHTML = `<div class="empty-state"><div>☺</div><b>No analyses yet</b><span>Paste feedback to begin.</span></div>`;
      return;
    }
    $('customer-list').innerHTML = items.map(i => {
      const sent = i.insights?.overall_sentiment || {};
      return `<div class="market-row" data-customer-id="${i.id}">
        <b>${escapeHtml((sent.label || 'analysis') + ' sentiment')}</b>
        <span>${formatDate(i.created_at)} · score ${escapeHtml(String(sent.score ?? '—'))}</span>
      </div>`;
    }).join('');
    document.querySelectorAll('[data-customer-id]').forEach(el => {
      el.addEventListener('click', () => {
        const item = items.find(i => String(i.id) === el.dataset.customerId);
        if (item) renderCustomerInsight(item.insights);
      });
    });
  } catch (e) { showToast(e.message, true); }
}

$('analyze-customer-btn')?.addEventListener('click', async () => {
  const btn = $('analyze-customer-btn');
  const text = $('customer-feedback')?.value.trim() || '';
  if (text.length < 5) { showToast('Paste some feedback.', true); return; }
  setBusy(btn, true, 'Analyzing...');
  const out = $('customer-output');
  if (out) out.innerHTML = `<div class="loading-state">Analyzing customer feedback…</div>`;
  try {
    const data = await api('/customer-insights', { method: 'POST', body: JSON.stringify({ feedback_text: text }) });
    renderCustomerInsight(data.insights);
    await loadCustomerInsights();
    showToast('Customer insights ready.');
  } catch (e) {
    if (out) out.innerHTML = `<div class="error-state">${escapeHtml(e.message)}</div>`;
    showToast(e.message, true);
  } finally { setBusy(btn, false); }
});

function renderCustomerInsight(i) {
  const out = $('customer-output');
  if (!i || !out) return;
  const sent = i.overall_sentiment || {};
  out.innerHTML = `
    <div class="panel peak-result-panel">
      <div class="panel-title"><div><h3>Customer insight</h3><p>${escapeHtml(sent.label || '')}
            · score ${escapeHtml(String(sent.score ?? '—'))} · confidence ${escapeHtml(sent.confidence || '—')}</p></div></div>
      ${(i.recurring_complaints||[]).length ? `<div class="peak-section"><h4>Recurring complaints</h4><ul class="bullet-list">${i.recurring_complaints.map(c => `<li><b>${escapeHtml(c.theme)}</b> <span class="tag">${escapeHtml(c.frequency)}</span><br><q>${escapeHtml(c.quote)}</q></li>`).join('')}</ul></div>` : ''}
      ${(i.feature_requests||[]).length ? `<div class="peak-section"><h4>Feature requests</h4><ul class="bullet-list">${i.feature_requests.map(r => `<li><b>${escapeHtml(r.request)}</b><br><q>${escapeHtml(r.quote)}</q></li>`).join('')}</ul></div>` : ''}
      ${(i.praise_themes||[]).length ? `<div class="peak-section"><h4>Praise</h4><ul class="bullet-list">${i.praise_themes.map(p => `<li><b>${escapeHtml(p.theme)}</b><br><q>${escapeHtml(p.quote)}</q></li>`).join('')}</ul></div>` : ''}
      ${(i.recommended_actions||[]).length ? `<div class="peak-section"><h4>Recommended actions</h4><ul class="bullet-list">${i.recommended_actions.map(a => `<li>${escapeHtml(a)}</li>`).join('')}</ul></div>` : ''}
    </div>`;
}

// =====================================================================
// PEAK MODULE 7: EXECUTIVE REPORTS
// =====================================================================
async function loadExecReports() {
  try {
    const data = await api('/exec-report');
    const items = data.reports || [];
    if (!$('exec-reports-list')) return;
    if (!items.length) {
      $('exec-reports-list').innerHTML = `<div class="empty-state"><div>◆</div><b>No reports yet</b><span>Generate your first report.</span></div>`;
      return;
    }
    $('exec-reports-list').innerHTML = items.map(r => `
      <div class="market-row" data-exec-id="${r.id}">
        <b>${escapeHtml(r.period)}</b>
        <span>${escapeHtml(r.focus || '—')} · ${formatDate(r.created_at)}</span>
      </div>`).join('');
    document.querySelectorAll('[data-exec-id]').forEach(el => {
      el.addEventListener('click', () => {
        const item = items.find(i => String(i.id) === el.dataset.execId);
        if (item) renderExecReport(item.report);
      });
    });
  } catch (e) { console.warn('Exec list:', e.message); }
}

$('generate-exec-btn')?.addEventListener('click', async () => {
  const btn = $('generate-exec-btn');
  setBusy(btn, true, 'Generating...');
  const out = $('exec-output');
  if (out) out.innerHTML = `<div class="loading-state">Synthesizing executive report — 30–60 seconds…</div>`;
  try {
    const data = await api('/exec-report', {
      method: 'POST',
      body: JSON.stringify({
        period: $('exec-period')?.value.trim() || 'Last quarter',
        focus: $('exec-focus')?.value.trim() || 'Full business intelligence review'
      })
    });
    renderExecReport(data.report);
    await loadExecReports();
    showToast('Executive report ready.');
  } catch (e) {
    if (out) out.innerHTML = `<div class="error-state">${escapeHtml(e.message)}</div>`;
    showToast(e.message, true);
  } finally { setBusy(btn, false); }
});

$('load-exec-history-btn')?.addEventListener('click', () => loadExecReports());

function renderExecReport(r) {
  const out = $('exec-output');
  if (!r || !out) return;
  out.innerHTML = `
    <div class="panel peak-result-panel">
      <div class="panel-title"><div><h3>${escapeHtml(r.title || 'Executive report')}</h3><p>${escapeHtml(r.period || '')}</p></div></div>
      ${r.executive_summary ? `<div class="peak-section"><h4>Executive summary</h4><p>${escapeHtml(r.executive_summary)}</p></div>` : ''}
      ${(r.key_findings||[]).length ? `<div class="peak-section"><h4>Key findings</h4><ul class="bullet-list">${r.key_findings.map(f => `<li>${escapeHtml(f.finding)} <span class="tag">${escapeHtml(f.source_module)}</span> <span class="tag">${escapeHtml(f.confidence)}</span></li>`).join('')}</ul></div>` : ''}
      ${(r.competitor_highlights||[]).length ? `<div class="peak-section"><h4>Competitor highlights</h4><ul class="bullet-list">${r.competitor_highlights.map(x => `<li>${escapeHtml(x)}</li>`).join('')}</ul></div>` : ''}
      ${(r.market_opportunities||[]).length ? `<div class="peak-section"><h4>Market opportunities</h4><ul class="bullet-list">${r.market_opportunities.map(x => `<li>${escapeHtml(x)}</li>`).join('')}</ul></div>` : ''}
      ${(r.financial_highlights||[]).length ? `<div class="peak-section"><h4>Financial highlights</h4><ul class="bullet-list">${r.financial_highlights.map(x => `<li>${escapeHtml(x)}</li>`).join('')}</ul></div>` : ''}
      ${(r.risk_flags||[]).length ? `<div class="peak-section"><h4>Risk flags</h4><ul class="bullet-list">${r.risk_flags.map(x => `<li>${escapeHtml(x.risk)} <span class="tag">${escapeHtml(x.severity)}</span> <span class="tag">${escapeHtml(x.source_module)}</span></li>`).join('')}</ul></div>` : ''}
      ${(r.metric_scorecard||[]).length ? `<div class="peak-section"><h4>Metric scorecard</h4>
        <div class="matrix-wrap"><table class="matrix-table">
          <thead><tr><th>Metric</th><th>Value</th><th>Direction</th></tr></thead>
          <tbody>${r.metric_scorecard.map(m => `<tr><td>${escapeHtml(m.metric)}</td><td>${escapeHtml(String(m.value))}</td><td>${escapeHtml(m.direction)}</td></tr>`).join('')}</tbody>
        </table></div></div>` : ''}
      ${(r.customer_signals||[]).length ? `<div class="peak-section"><h4>Customer signals</h4><ul class="bullet-list">${r.customer_signals.map(x => `<li>${escapeHtml(x)}</li>`).join('')}</ul></div>` : ''}
      ${(r.evidence_gaps||[]).length ? `<div class="peak-section"><h4>Evidence gaps</h4><ul class="bullet-list">${r.evidence_gaps.map(x => `<li>${escapeHtml(x)}</li>`).join('')}</ul></div>` : ''}
      ${(r.strategic_recommendations||[]).length ? `<div class="peak-section"><h4>Strategic recommendations</h4><ul class="bullet-list">${r.strategic_recommendations.map(x => `<li><b>[${escapeHtml(x.priority || 'P1')}]</b> ${escapeHtml(x.recommendation)}<br><small class="muted">${escapeHtml(x.rationale)}</small></li>`).join('')}</ul></div>` : ''}
      ${r.methodology_note ? `<div class="peak-section muted"><small>${escapeHtml(r.methodology_note)}</small></div>` : ''}
    </div>`;
}

// =====================================================================
// PEAK MODULE 8: STRATEGIC ADVISOR
// =====================================================================
async function loadAdvisorHistory() {
  try {
    const data = await api('/strategic-query/history');
    const items = data.history || [];
    if (!$('advisor-history')) return;
    if (!items.length) {
      $('advisor-history').innerHTML = `<div class="empty-state"><div>✦</div><b>No questions yet</b><span>Ask your first strategic question.</span></div>`;
      return;
    }
    $('advisor-history').innerHTML = items.map(h => `
      <div class="market-row" data-advisor-id="${h.id}">
        <b>${escapeHtml(h.question)}</b>
        <span>${formatDate(h.created_at)}</span>
      </div>`).join('');
    document.querySelectorAll('[data-advisor-id]').forEach(el => {
      el.addEventListener('click', () => {
        const item = items.find(i => String(i.id) === el.dataset.advisorId);
        if (item) {
          $('advisor-question').value = item.question;
          $('advisor-output').innerHTML = `
            <div class="panel peak-result-panel">
              <div class="panel-title"><div><h3>${escapeHtml(item.question)}</h3><p>Saved answer</p></div></div>
              <div class="peak-section"><div class="message-bubble">${escapeHtml(item.answer)}</div></div>
            </div>`;
        }
      });
    });
  } catch (e) { console.warn('Advisor history:', e.message); }
}

document.querySelectorAll('.advisor-example').forEach(b => {
  b.addEventListener('click', () => {
    if ($('advisor-question')) $('advisor-question').value = b.dataset.q;
  });
});

$('load-advisor-history-btn')?.addEventListener('click', () => loadAdvisorHistory());

$('ask-advisor-btn')?.addEventListener('click', async () => {
  const btn = $('ask-advisor-btn');
  const question = $('advisor-question')?.value.trim() || '';
  if (question.length < 5) { showToast('Ask a question (5+ chars).', true); return; }
  setBusy(btn, true, 'Thinking...');
  const out = $('advisor-output');
  if (out) out.innerHTML = `<div class="loading-state">Retrieving evidence from all modules + your PDFs. This may take 30–60 seconds…</div>`;
  try {
    const data = await api('/strategic-query', { method: 'POST', body: JSON.stringify({ question }) });
    renderAdvisorResult(data.result, data.sources, question);
    await loadAdvisorHistory();
    showToast('Advisor answer ready.');
  } catch (e) {
    if (out) out.innerHTML = `<div class="error-state">${escapeHtml(e.message)}</div>`;
    showToast(e.message, true);
  } finally { setBusy(btn, false); }
});

function renderAdvisorResult(r, sources, question) {
  const out = $('advisor-output');
  if (!r || !out) return;
  const chain = (r.reasoning_chain || []).map(step => `
    <div class="reasoning-step">
      <div class="reasoning-dot"></div>
      <div>
        <b>${escapeHtml(step.step)}</b>
        <p>${escapeHtml(step.evidence)}</p>
        <span class="tag">${escapeHtml(step.source)}</span>
      </div>
    </div>`).join('');
  const recs = (r.recommendations || []).map(x => `
    <li><b>[${escapeHtml(x.priority || 'P1')}]</b> ${escapeHtml(x.action)}<br><small class="muted">${escapeHtml(x.rationale)}</small></li>`).join('');
  const calc = (r.calculations || []).length
    ? `<div class="peak-section"><h4>Calculations</h4><ul class="bullet-list mono">${r.calculations.map(c => `<li>${escapeHtml(c)}</li>`).join('')}</ul></div>` : '';
  const gaps = (r.evidence_gaps || []).length
    ? `<div class="peak-section"><h4>Evidence gaps</h4><ul class="bullet-list">${r.evidence_gaps.map(g => `<li>${escapeHtml(g)}</li>`).join('')}</ul></div>` : '';
  const sourceChips = (sources || []).length
    ? `<div class="message-sources">${sources.map(s => `<span class="source-chip">▤ ${escapeHtml(s.filename)}${s.page ? ' · p.' + s.page : ''}</span>`).join('')}</div>`
    : '';
  out.innerHTML = `
    <div class="panel peak-result-panel">
      <div class="panel-title"><div><h3>${escapeHtml(question)}</h3><p>Confidence: ${escapeHtml(r.confidence || '—')}</p></div></div>
      <div class="peak-section">
        <div class="message-bubble">${escapeHtml(r.answer || '')}</div>
        ${sourceChips}
      </div>
      ${chain ? `<div class="peak-section"><h4>Reasoning chain</h4><div class="reasoning-chain">${chain}</div></div>` : ''}
      ${calc}
      ${recs ? `<div class="peak-section"><h4>Recommendations</h4><ul class="bullet-list">${recs}</ul></div>` : ''}
      ${gaps}
    </div>`;
}

// =====================================================================
// ADMIN UI CONSOLE
// =====================================================================
async function renderAdmin() {
  if (currentUser?.role !== 'admin') {
    showToast('Admin access required.', true);
    navigate('overview');
    return;
  }
  const ov = await api('/admin/overview');
  const stats = $('admin-stats');
  if (stats) {
    stats.innerHTML = `
      ${statCard('Total users', ov.total_users)}
      ${statCard('Active Pro', ov.active_pro)}
      ${statCard('Active Business', ov.active_business)}
      ${statCard('Expired', ov.expired_subscriptions)}
      ${statCard('Pending', ov.pending_requests)}
    `;
  }
  await loadAdminUsers();
  await loadAdminPayments();
}

function statCard(label, value) {
  return `<div class="metric-card">
    <div class="metric-head"><span>${escapeHtml(label)}</span></div>
    <div class="metric-value">${value}</div>
  </div>`;
}

async function loadAdminUsers(q = '') {
  const data = await api(`/admin/subscriptions?q=${encodeURIComponent(q)}`);
  const tbody = document.querySelector('#admin-users-table tbody');
  if (!tbody) return;
  tbody.innerHTML = data.users.map(u => {
    const plan = u.account_plan || 'Basic';
    const status = u.sub_status || 'no subscription';
    const expires = u.expires_at
      ? (u.expires_at < data.now
         ? `<span class="bad">${escapeHtml(u.expires_at)}</span>`
         : escapeHtml(u.expires_at))
      : '—';
    return `<tr>
      <td>${escapeHtml(u.email)}</td>
      <td>${escapeHtml(u.business_name)}</td>
      <td><span class="tag">${escapeHtml(plan)}</span></td>
      <td><span class="tag">${escapeHtml(status)}</span></td>
      <td>${expires}</td>
      <td>
        <button class="btn btn-secondary btn-small" data-admin-act="activate" data-uid="${u.user_id}">Activate</button>
        <button class="btn btn-secondary btn-small" data-admin-act="extend" data-uid="${u.user_id}">Extend</button>
        <button class="btn btn-secondary btn-small" data-admin-act="change" data-uid="${u.user_id}">Change</button>
        <button class="btn btn-secondary btn-small" data-admin-act="revoke" data-uid="${u.user_id}">Revoke</button>
      </td></tr>`;
  }).join('');
  tbody.querySelectorAll('[data-admin-act]').forEach(b => {
    b.addEventListener('click', () => adminAction(b.dataset.adminAct, +b.dataset.uid));
  });
}

async function loadAdminPayments() {
  const data = await api('/admin/payments');
  const tbody = document.querySelector('#admin-payments-table tbody');
  if (!tbody) return;
  tbody.innerHTML = data.payments.map(p => `
    <tr>
      <td>${escapeHtml(p.paid_at || '')}</td>
      <td>${escapeHtml(p.email)}</td>
      <td><span class="tag">${escapeHtml(p.plan)}</span></td>
      <td>${escapeHtml(p.currency)} ${money(p.amount)}</td>
      <td>${escapeHtml(p.transaction_reference)}</td>
      <td>${escapeHtml(p.period_start || '')} → ${escapeHtml(p.period_end || '')}</td>
      <td>${escapeHtml(p.verified_by_email || '—')}</td>
    </tr>`).join('');
}

async function adminAction(kind, userId) {
  try {
    if (kind === 'activate') {
      const plan = prompt('Plan (Pro or Business):', 'Pro');
      if (!plan || !/^(Pro|Business)$/i.test(plan)) return showToast('Invalid plan.', true);
      const amount = parseFloat(prompt('Amount received:', '0') || '0');
      if (!(amount > 0)) return showToast('Amount must be positive.', true);
      const ref = prompt('Transaction reference:');
      if (!ref) return showToast('Reference required.', true);
      const notes = prompt('Notes (optional):', '') || '';
      const res = await api('/admin/subscriptions/activate', {
        method: 'POST',
        body: JSON.stringify({
          user_id: userId,
          plan: plan[0].toUpperCase() + plan.slice(1).toLowerCase(),
          amount, transaction_reference: ref, notes,
        }),
      });
      showToast(res.message);
    } else if (kind === 'extend') {
      const days = parseInt(prompt('Extend by how many days?', '30') || '30', 10);
      if (!(days > 0)) return;
      const res = await api('/admin/subscriptions/extend', {
        method: 'POST', body: JSON.stringify({ user_id: userId, days }),
      });
      showToast(res.message);
    } else if (kind === 'change') {
      const plan = prompt('New plan (Pro or Business):', 'Business');
      if (!plan || !/^(Pro|Business)$/i.test(plan)) return;
      const amountStr = prompt('Amount (leave blank to skip payment record):', '');
      const refStr = amountStr ? prompt('Transaction reference:', '') : '';
      const res = await api('/admin/subscriptions/change-plan', {
        method: 'POST',
        body: JSON.stringify({
          user_id: userId,
          new_plan: plan[0].toUpperCase() + plan.slice(1).toLowerCase(),
          amount: amountStr ? parseFloat(amountStr) : null,
          transaction_reference: refStr || null,
        }),
      });
      showToast(res.message);
    } else if (kind === 'revoke') {
      if (!confirm('Revoke paid access for this user? They will be downgraded to Basic.')) return;
      const reason = prompt('Reason (optional):', '') || '';
      const res = await api('/admin/subscriptions/revoke', {
        method: 'POST', body: JSON.stringify({ user_id: userId, reason }),
      });
      showToast(res.message);
    }
    await renderAdmin();
  } catch (e) { showToast(e.message, true); }
}

$('admin-refresh')?.addEventListener('click', () => renderAdmin());
$('admin-search')?.addEventListener('input', e => {
  clearTimeout(window._adminSearchTimer);
  window._adminSearchTimer = setTimeout(() => loadAdminUsers(e.target.value), 300);
});
$('admin-expire-now')?.addEventListener('click', async () => {
  try {
    const r = await api('/admin/expire-now', { method: 'POST' });
    showToast(`Expiry sweep complete — ${r.downgraded} user(s) downgraded.`);
    await renderAdmin();
  } catch (e) { showToast(e.message, true); }
});

// =====================================================================
// LANDING PAGE, LEGAL & UI CONTROLS
// =====================================================================
const landingNav = document.getElementById('landing-nav');

// Mobile landing navigation toggle
document.getElementById('nav-mobile-toggle')?.addEventListener('click', () => {
  const links = document.querySelector('.nav-links');
  if (!links) return;
  const isShown = links.dataset.mobileOpen === 'true';
  if (isShown) {
    links.dataset.mobileOpen = 'false';
    links.removeAttribute('style');
  } else {
    links.dataset.mobileOpen = 'true';
    Object.assign(links.style, {
      display: 'flex',
      position: 'fixed',
      top: '64px',
      left: '0',
      right: '0',
      background: 'rgba(8, 12, 23, 0.96)',
      padding: '16px 6%',
      flexDirection: 'column',
      gap: '14px',
      borderBottom: '1px solid #253047',
      zIndex: '99'
    });
  }
});

document.querySelectorAll('.nav-links a').forEach(link => {
  link.addEventListener('click', () => {
    const links = document.querySelector('.nav-links');
    if (links && links.dataset.mobileOpen === 'true') {
      links.dataset.mobileOpen = 'false';
      links.removeAttribute('style');
    }
  });
});

window.addEventListener('scroll', () => {
  if (landingNav) landingNav.classList.toggle('scrolled', window.scrollY > 40);
});

function openAuth(mode = 'login') {
  document.getElementById('landing-screen')?.classList.add('hidden');
  document.getElementById('auth-screen')?.classList.remove('hidden');
  setAuthMode(mode);
  window.scrollTo({ top: 0 });
}

document.getElementById('nav-signin')?.addEventListener('click', () => openAuth('login'));
document.getElementById('nav-signup')?.addEventListener('click', () => openAuth('register'));
document.getElementById('hero-cta-primary')?.addEventListener('click', () => openAuth('register'));
document.getElementById('contact-start')?.addEventListener('click', () => openAuth('register'));
document.getElementById('hero-cta-secondary')?.addEventListener('click', () => showToast('Demo video coming soon.'));
document.getElementById('auth-back')?.addEventListener('click', () => {
  document.getElementById('auth-screen')?.classList.add('hidden');
  document.getElementById('landing-screen')?.classList.remove('hidden');
});

async function googleAuth(mode) {
  const termsId = mode === 'login' ? 'login-terms' : 'register-terms';
  if (!$(termsId)?.checked) {
    showToast('Please agree to the Terms and Privacy Policy first.', true);
    return;
  }
  showToast('Google sign-in coming soon. Please use email for now.', true);
}
$('google-signin-btn')?.addEventListener('click', () => googleAuth('login'));
$('google-signup-btn')?.addEventListener('click', () => googleAuth('register'));

const LEGAL_CONTENT = {
  terms: `
    <h2>Terms of Service</h2>
    <p><em>Last updated: November 2026</em></p>
    <h3>1. Acceptance of Terms</h3>
    <p>By creating an account or using Carbon OS ("the Service"), you agree to these Terms. If you do not agree, do not use the Service.</p>
    <h3>2. Description of Service</h3>
    <p>Carbon OS is a business intelligence workspace that indexes documents you upload and uses AI to answer questions. The Service is provided "as is" and "as available."</p>
    <h3>3. Your Account</h3>
    <p>You are responsible for maintaining the confidentiality of your login credentials and for all activity under your account. Notify us immediately of unauthorized use.</p>
    <h3>4. Your Content</h3>
    <p>You retain all rights to the documents you upload. You grant Carbon OS a limited license to process, store and index your content solely to provide the Service. Do not upload content you are not authorized to share.</p>
    <h3>5. Acceptable Use</h3>
    <p>You agree not to use the Service for illegal purposes, to upload malicious files, to attempt to breach security, or to resell access without permission.</p>
    <h3>6. Subscriptions &amp; Payment</h3>
    <p>Paid plans are activated manually after our team verifies your bank transfer via WhatsApp. Subscriptions renew at the end of the period unless cancelled. Contact us via WhatsApp to renew, extend or cancel.</p>
    <h3>7. AI Output Disclaimer</h3>
    <p>Carbon OS uses AI to generate answers. AI can make mistakes. Always verify important decisions against original documents and data. We are not liable for decisions made based on AI output.</p>
    <h3>8. Limitation of Liability</h3>
    <p>To the maximum extent permitted by law, Carbon OS is not liable for indirect, incidental or consequential damages arising from your use of the Service.</p>
    <h3>9. Changes to Terms</h3>
    <p>We may update these Terms. Continued use after changes constitutes acceptance.</p>
    <h3>10. Contact</h3>
    <p>Questions? WhatsApp us at <a href="https://wa.me/923341352535" target="_blank">0334 1352535</a>.</p>
  `,
  privacy: `
    <h2>Privacy Policy</h2>
    <p><em>Last updated: November 2026</em></p>
    <h3>1. Information We Collect</h3>
    <p>We collect: your name, email, business name, password (hashed), documents you upload, and questions you ask. We also collect basic usage data (page views, errors).</p>
    <h3>2. How We Use Your Information</h3>
    <p>We use your information to: provide and improve the Service, answer your questions using AI, process subscription payments, and communicate with you about your account.</p>
    <h3>3. Document Storage</h3>
    <p>Documents you upload are stored in your workspace, indexed for retrieval, and only accessible to your account. We do not share your documents with other customers.</p>
    <h3>4. AI Processing</h3>
    <p>Your questions and document content are processed by AI to generate answers. We do not sell your data. AI providers are bound by confidentiality agreements.</p>
    <h3>5. Data Retention</h3>
    <p>We retain your data for as long as your account is active. You can delete documents at any time. To delete your account, contact us on WhatsApp.</p>
    <h3>6. Security</h3>
    <p>We use industry-standard security including encrypted passwords and secure connections. No system is 100% secure; please use a strong unique password.</p>
    <h3>7. Cookies</h3>
    <p>We use localStorage to keep you signed in. We do not use third-party advertising cookies.</p>
    <h3>8. Your Rights</h3>
    <p>You may request access, correction or deletion of your data by contacting us. We will respond within 30 days.</p>
    <h3>9. Contact</h3>
    <p>Privacy questions? WhatsApp <a href="https://wa.me/923341352535" target="_blank">0334 1352535</a>.</p>
  `
};

function openLegal(kind) {
  const modal = $('legal-modal');
  const body = $('legal-body');
  if (!modal || !body) return;
  body.innerHTML = LEGAL_CONTENT[kind] || '<p>Content not found.</p>';
  modal.classList.remove('hidden');
  document.body.style.overflow = 'hidden';
}

function closeLegal() {
  $('legal-modal')?.classList.add('hidden');
  document.body.style.overflow = '';
}

document.querySelectorAll('[data-legal]').forEach(a => {
  a.addEventListener('click', e => {
    e.preventDefault();
    openLegal(a.dataset.legal);
  });
});
document.querySelectorAll('[data-close-legal]').forEach(b => {
  b.addEventListener('click', closeLegal);
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') closeLegal();
});

function initRevealObserver() {
  const obs = new IntersectionObserver((entries) => {
    entries.forEach(e => {
      if (e.isIntersecting) {
        e.target.classList.add('visible');
        obs.unobserve(e.target);
      }
    });
  }, { threshold: 0.12 });
  document.querySelectorAll('.reveal:not(.visible)').forEach(el => obs.observe(el));
}

function animateCounters() {
  const targets = [
    { el: document.getElementById('proof-counter-1'), to: 1200, suffix: '+' },
    { el: document.getElementById('proof-counter-2'), to: 45000, suffix: '+' },
    { el: document.getElementById('proof-counter-3'), to: 8500, suffix: '' }
  ];
  targets.forEach(({ el, to, suffix }) => {
    if (!el) return;
    const dur = 1800;
    const t0 = performance.now();
    function tick(t) {
      const p = Math.min(1, (t - t0) / dur);
      const eased = 1 - Math.pow(1 - p, 3);
      el.textContent = Math.floor(eased * to).toLocaleString() + suffix;
      if (p < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  });
}

(function initParticles() {
  const container = document.getElementById('hero-particles');
  if (!container) return;
  for (let i = 0; i < 30; i++) {
    const p = document.createElement('div');
    p.className = 'hero-particle';
    p.style.left = Math.random() * 100 + '%';
    p.style.bottom = Math.random() * 100 + '%';
    p.style.animationDuration = (8 + Math.random() * 12) + 's';
    p.style.animationDelay = (Math.random() * 8) + 's';
    p.style.opacity = 0.15 + Math.random() * 0.4;
    container.appendChild(p);
  }
})();

document.querySelectorAll('[data-tilt]').forEach(card => {
  card.addEventListener('mousemove', e => {
    const rect = card.getBoundingClientRect();
    const x = (e.clientX - rect.left) / rect.width - 0.5;
    const y = (e.clientY - rect.top) / rect.height - 0.5;
    card.style.transform = `perspective(800px) rotateY(${x * 8}deg) rotateX(${-y * 8}deg) translateY(-4px)`;
  });
  card.addEventListener('mouseleave', () => {
    card.style.transform = '';
  });
});

async function renderLandingPricing() {
  const grid = document.getElementById('landing-plans');
  if (!grid) return;
  const p = await loadPricing();
  if (!p) {
    grid.innerHTML = '<p style="color:var(--muted);text-align:center">Pricing temporarily unavailable. Contact us on WhatsApp.</p>';
    return;
  }
  const plans = ['Basic', 'Pro', 'Business'];
  grid.innerHTML = plans.map(name => {
    const info = p.plans[name];
    const isPaid = name !== 'Basic';
    const bullets = paidPlanBullets(name, info.limits);
    return `
      <div class="landing-plan-card ${name === 'Pro' ? 'featured' : ''}">
        ${name === 'Pro' ? '<div class="featured-ribbon">MOST POPULAR</div>' : ''}
        <div class="plan-top">
          <div class="plan-symbol ${name.toLowerCase()}-symbol">${name === 'Basic' ? '○' : name === 'Pro' ? '✳' : '◇'}</div>
          <span class="plan-tag">${name === 'Basic' ? 'FREE' : 'PAID'}</span>
        </div>
        <h3>${name}</h3>
        <div class="landing-plan-price">${escapeHtml(info.price_display)}<span>per ${p.period_days} days</span></div>
        <ul>${bullets.map(b => `<li>✓ ${escapeHtml(b)}</li>`).join('')}</ul>
        ${isPaid
          ? `<button class="btn ${name === 'Pro' ? 'btn-primary' : 'btn-secondary'} full landing-plan-cta" data-plan="${name}">Get ${name} <span>→</span></button>`
          : `<button class="btn btn-secondary full" id="landing-start-basic">Start free <span>→</span></button>`}
      </div>`;
  }).join('');
  grid.querySelectorAll('.landing-plan-cta').forEach(b => {
    b.addEventListener('click', () => openWhatsApp(b.dataset.plan));
  });
  document.getElementById('landing-start-basic')?.addEventListener('click', () => openAuth('register'));
}

// =====================================================================
// BOOTSTRAP INITIALIZATION
// =====================================================================
async function bootstrap() {
  if (!token) {
    document.getElementById('landing-screen')?.classList.remove('hidden');
    document.getElementById('auth-screen')?.classList.add('hidden');
    document.getElementById('app-screen')?.classList.add('hidden');
    renderLandingPricing();
    return;
  }
  try {
    await enterApp();
  } catch (e) {
    console.warn('Session restore failed:', e.message);
    token = '';
    currentUser = null;
    localStorage.removeItem('carbon_token');
    document.getElementById('landing-screen')?.classList.remove('hidden');
    document.getElementById('auth-screen')?.classList.add('hidden');
    renderLandingPricing();
  }
}

window.addEventListener('load', () => {
  setTimeout(() => {
    $('loader')?.classList.add('hidden');
    document.querySelectorAll('.landing-hero .reveal').forEach(el => el.classList.add('visible'));
    initRevealObserver();
    animateCounters();
    bootstrap();
  }, 800);
});
