# ElvoLabs — Unified AI SaaS Ecosystem

> **"Building Intelligence. Creating Possibilities."**

ElvoLabs is a next-generation SaaS marketplace uniting two specialized multi-agent AI operating systems under one private account:

1. **CarbonOS** — Multi-tenant business intelligence, private PDF RAG (`all-MiniLM-L6-v2` + Chroma), competitor/market intelligence, Tavily research, Resend executive reports, deterministic Python financials, risk scenarios, customer insights, and AI Strategic Advisor.
2. **ScholarOS** — Complete LangGraph multi-agent academic, learning, and research intelligence platform built around the real agents in `ScholarOS/Agents/` (`SyllabusDB`, `ExamDB`, `ResearchDB`, Groq inference, and live OpenAlex academic literature discovery).

---

## Business Model & User Journey

```
Public Website (/)  →  Central Auth (/login, /signup)  →  Marketplace (/dashboard)
     →  Instant Free Forever Basic Activation (OR Verified Paid Checkout)
     →  Authorized Product Workspaces (/carbonos, /scholaros)
```

- **CarbonOS Basic** — **FREE FOREVER**. Authenticated users activate immediately with zero payment or approval (`expires_at = null`). Never charged.
- **ScholarOS Basic** — **FREE FOREVER**. Authenticated users activate immediately with zero payment or approval (`expires_at = null`). Never charged.
- **Paid Plans — all prices are monthly recurring:** CarbonOS Pro **PKR 5,000/month**, CarbonOS Business **PKR 10,000/month**, ScholarOS Pro **PKR 2,000/month**, ScholarOS Max **PKR 5,000/month**. Each renews automatically every 30 days, shows its next renewal date in the marketplace, and can be cancelled anytime (access continues until period end). Paid plans are completely independent per product and activate **exclusively** after cryptographically verified webhook confirmation from **Stripe** or **Safepay** (or authorized admin override via `/hidden-admin`). Verified renewal webhooks (`invoice.paid` / subscription payments) extend the paid period automatically.
- **No WhatsApp subscription flow exists anywhere in ElvoLabs.**
- **No simulated payments:** If gateway credentials are missing from environment variables, checkout honestly returns `503 payment_setup_required` and guides configuration.

---

## Visual & Motion Architecture

- **Palette:** Warm ivory (`#f6f3ee`), soft off-white surfaces, muted charcoal ink (`#1e222b`), deep midnight slate (`#131b2c`), restrained slate blue (`#355070`), and soft muted lavender (`#6d6a96`) — a calm editorial system with no neon.
- **Typography:** `Newsreader` (editorial serif), `Inter` (UI), `JetBrains Mono` (eyebrows/labels).
- **Motion & Sound:** GSAP + ScrollTrigger reveals and gentle parallax (graceful CSS/IntersectionObserver fallback), optional Web Audio interface sounds that are **off by default**, persisted per-user, and fully `prefers-reduced-motion` compliant.
- **Unified Workspaces:** `/scholaros` uses the same ivory/midnight-slate system; the integrated `/carbonos` workspace is reskinned to match via the ElvoLabs bridge.

---

## Quick Start

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
# Set GROQ_API_KEY, SECRET_KEY, BOOTSTRAP_ADMIN_EMAIL, BOOTSTRAP_ADMIN_PASSWORD in .env
uvicorn elvolabs.main:app --reload --port 8000
```

Routes:
- `/` — Public cinematic landing page
- `/login` & `/signup` — Central authentication
- `/dashboard` — Authenticated marketplace (Free Forever Basic activation & paid checkout)
- `/carbonos` — Integrated CarbonOS workspace (protected by central auth + CarbonOS entitlement)
- `/scholaros` — ScholarOS LangGraph studio (protected by central auth + ScholarOS entitlement)
- `/hidden-admin` — RBAC-protected administrator console (`role == "admin"`)
- `/api/health` — Railway health check

---

## Testing

```bash
python tests/test_elvolabs.py
```

See [DEPLOYMENT_RAILWAY.md](DEPLOYMENT_RAILWAY.md) for production Railway deployment steps.
