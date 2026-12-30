# ElvoLabs — Railway Production Deployment Guide

This guide walks through deploying the unified **ElvoLabs** monorepo (Core Platform + CarbonOS + ScholarOS) to Railway with PostgreSQL persistence and persistent file/vector storage.

## 1. Repository Preparation
1. Ensure `.env`, `.venv/`, `data/`, and `*.sqlite3` are NOT committed (covered by `.gitignore` and `.dockerignore`).
2. Confirm the repository root contains:
   - `Dockerfile`
   - `railway.toml`
   - `requirements.txt`
   - `alembic.ini` & `alembic/`
   - `elvolabs/`
   - `app/`
   - `static/`
   - `.env.example`

## 2. Connect GitHub & Create Railway Project
1. Push the repository to GitHub.
2. In Railway, click **New Project → Deploy from GitHub repo** and select your repository.
3. Railway detects `railway.toml` and `Dockerfile` automatically.

## 3. Root Directory & Dockerfile Path
- **Root Directory:** `/` (or `carbon-os` if deploying from the outer monorepo folder containing `carbon-os/` and `ScholarOS/`).
- **Dockerfile Path:** `Dockerfile`
- **Start Command:** Configured in `railway.toml`:
  ```sh
  sh -c 'alembic upgrade head || true; uvicorn elvolabs.main:app --host 0.0.0.0 --port ${PORT:-8000}'
  ```

## 4. Provision PostgreSQL
1. In your Railway project, click **+ New → Database → Add PostgreSQL**.
2. Railway automatically exposes `DATABASE_URL` in the PostgreSQL service.
3. Link `DATABASE_URL` as a variable reference inside the ElvoLabs web service:
   ```
   DATABASE_URL=${{Postgres.DATABASE_URL}}
   ```
   (ElvoLabs automatically normalizes `postgres://` to `postgresql://` for SQLAlchemy 2.x.)

## 5. Persistent Storage (Volume)
To preserve uploaded PDFs, CarbonOS Chroma vectors, and ScholarOS `SyllabusDB` / `ExamDB` / `ResearchDB` vectors across redeployments:
1. Open the ElvoLabs service → **Volumes → + Add Volume**.
2. Mount Path: `/srv/elvolabs/data`
3. Set environment variables:
   ```
   DATA_DIR=/srv/elvolabs/data
   CARBON_DATA_DIR=/srv/elvolabs/data
   ```

## 6. Environment Variables
Add these in Railway → Service → **Variables**:

| Variable | Required | Description |
|---|---|---|
| `ENVIRONMENT` | Yes | `production` |
| `SECRET_KEY` | Yes | Long random secret (48+ chars) |
| `SESSION_SECRET` | Yes | Separate long random secret |
| `COOKIE_SECURE` | Yes | `1` (Railway serves HTTPS) |
| `DATABASE_URL` | Yes | `${{Postgres.DATABASE_URL}}` |
| `DATA_DIR` | Yes | `/srv/elvolabs/data` |
| `CARBON_DATA_DIR` | Yes | `/srv/elvolabs/data` |
| `FRONTEND_URL` | Yes | Your Railway/custom HTTPS domain |
| `CORS_ORIGINS` | Yes | Same HTTPS origin(s), comma-separated |
| `BOOTSTRAP_ADMIN_EMAIL` | First boot | Initial admin email |
| `BOOTSTRAP_ADMIN_PASSWORD` | First boot | Strong admin password (rotate/remove after first login if desired) |
| `GROQ_API_KEY` | Yes (AI) | Powers ScholarOS & CarbonOS |
| `SCHOLAROS_GROQ_MODEL` | Optional | Default: `openai/gpt-oss-20b` |
| `GROQ_MODEL` | Optional | Default: `openai/gpt-oss-120b` |
| `MISTRAL_API_KEY` | Optional | CarbonOS Mistral failover |
| `GEMINI_API_KEY` | Optional | CarbonOS Gemini failover |
| `LLM_FALLBACK_ORDER` | Optional | `groq,mistral,gemini` |
| `OPENALEX_API_KEY` | Optional | Higher OpenAlex rate limits for ScholarOS |
| `OPENALEX_MAILTO` | Recommended | Contact email for OpenAlex polite pool |
| `TAVILY_API_KEY` | Optional | CarbonOS external web research (Pro+) |
| `RESEND_API_KEY` | Optional | Password reset & emailed research reports |
| `RESEND_FROM_EMAIL` | Optional | Verified sender address in Resend |
| `PAYMENT_PROVIDER` | Optional | `auto` \| `stripe` \| `safepay` (blank = honest setup-required state) |
| `STRIPE_SECRET_KEY` | Optional (Paid) | Enables live Stripe Checkout for paid tiers |
| `STRIPE_WEBHOOK_SECRET` | Optional (Paid) | Verifies Stripe HMAC signatures before activating paid access |
| `SAFEPAY_SECRET_KEY` | Optional (Paid) | Enables live Safepay Checkout for paid tiers |
| `SAFEPAY_WEBHOOK_SECRET` | Optional (Paid) | Verifies Safepay HMAC signatures before activating paid access |
| `DEFAULT_SUBSCRIPTION_DAYS` | Optional | Paid duration in days (default: `30`; Basic is Free Forever) |

## 7. Deploy & Domain Configuration
1. Trigger **Deploy**.
2. Once live, go to **Settings → Networking → Generate Domain** (or attach your custom domain).
3. Update `FRONTEND_URL` and `CORS_ORIGINS` to match the final `https://` URL.

## 8. Health Check
- Healthcheck path: `/api/health`
- Expected HTTP 200 JSON:
  ```json
  {
    "status": "ok",
    "service": "ElvoLabs",
    "tagline": "Building Intelligence. Creating Possibilities.",
    "version": "1.0.0",
    "database": {"connected": true, "engine": "postgresql"},
    "products": ["carbonos", "scholaros"]
  }
  ```

## 9. Troubleshooting
- **503 on AI routes:** Verify `GROQ_API_KEY` (or `MISTRAL_API_KEY` / `GEMINI_API_KEY` for CarbonOS) is set in Railway Variables.
- **OpenAlex HTTP 429:** Add `OPENALEX_MAILTO` and/or `OPENALEX_API_KEY`.
- **Login cookie not persisting:** Confirm `COOKIE_SECURE=1` is only used over HTTPS, and `FRONTEND_URL` matches the exact browser origin.
- **Vectors/PDFs disappear on redeploy:** Confirm the Railway Volume is mounted at `/srv/elvolabs/data` and `DATA_DIR=/srv/elvolabs/data`.
- **Database errors on startup:** Ensure the PostgreSQL service is running and `DATABASE_URL` is referenced correctly.
- **First admin login fails:** Check `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` were present during initial startup (or add the email to `ADMIN_EMAILS`).
