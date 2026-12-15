# SupportPilot & CloudNotes — Complete System

An autonomous AI customer support operations platform built around strict policy enforcement in code so **nobody has to trust the AI**.
- **CloudNotes (`cloudnotes/`)**: Customer-facing SaaS app (React 19 + Vite frontend, FastAPI + Supabase Auth + Stripe Test Mode + floating support chat widget).
- **SupportPilot (`supportpilotapp/`)**: Staff operations & governance console (React 19 + Vite frontend, FastAPI + PostgreSQL + Stripe webhooks + Groq/OpenAI-compatible LLM).

> **Core Safety Rule**: All refund windows, caps, and permissions live in deterministic Python policy code (`supportpilotapp/backend/app/domain/policy.py` and `services/actions.py`), never only in LLM prompts. The AI never calls Stripe directly and never tells a customer an action succeeded until Stripe confirms it.

---

## Architecture & Services

| Component | Path | Local Dev Port | Production |
| --- | --- | --- | --- |
| CloudNotes Frontend | `cloudnotes/frontend` | `http://localhost:5173` | Vercel (`https://cloudnotesai.vercel.app`) |
| CloudNotes Backend | `cloudnotes/backend` | `http://localhost:8000` | Render |
| SupportPilot Frontend | `supportpilotapp/frontend` | `http://localhost:5174` | Vercel (`https://supportpilotai.vercel.app`) |
| SupportPilot Backend | `supportpilotapp/backend` | `http://localhost:8001` | Render |

---

## Role Matrix (`supportpilotapp`)

Staff accounts use invite-only signup (`?invite=<token>`) or admin bootstrap, PBKDF2-SHA256 password hashing, JWT cookies/Bearer auth, and strict RBAC:

| Capability | `agent` | `approver` | `admin` | `viewer` |
| --- | --- | --- | --- | --- |
| View tickets, dashboard, performance, audit logs, security ops read | Yes | Yes | Yes | Yes |
| View live chat queue (`/api/live/queue`) | Yes | No (`403`) | Yes | Yes |
| View all active live chats (`/api/live/all`) | No | No | Yes | Yes |
| Accept, reply, release live chats (`/api/live/accept`, `/send`, `/release`) | Yes | No (`403`) | Yes | No (`403`) |
| Reply to tickets (`/api/tickets/{id}/reply`) | Yes | No (`403`) | Yes | No (`403`) |
| Update ticket status / flag AI wrong (`/status`, `/flag-wrong`) | Yes | Yes | Yes | No (`403`) |
| Take over an assigned ticket (`/api/tickets/{id}/takeover`) | Own/unassigned | No (`403`) | Any (records previous agent) | No (`403`) |
| Decide refund/cancellation approvals (`/api/approvals/{id}/decide` & personal email link) | No (`403`) | Yes | Yes | No (`403`) |
| Settings, Kill Switch, Watching Mode, Auto Mode toggles, Test Suite runner, User & Invite management | No (`403`) | No (`403`) | Yes | No (`403`) |

> **Live Hand-off Priority**: Online `agent` users (heartbeat within 90s and `availability = 'available'`) receive live chat hand-offs first; available `admin` users act as a fallback only when no agent is online.

---

## Environment Variables (All 4 Services)

> Keep `.env` files out of git (only commit `.env.example`).

### 1. CloudNotes Backend (`cloudnotes/backend/.env`)

| Variable | Required | Default / Example | Description |
| --- | --- | --- | --- |
| `DATABASE_URL` | Yes | `postgresql://...` | Postgres/Supabase database URL |
| `SUPABASE_URL` | Yes | `https://your-project.supabase.co` | Supabase project URL (used for JWKS & fallback auth) |
| `SUPABASE_ANON_KEY` | Yes | `...` | Supabase anon/public key |
| `SUPABASE_JWT_SECRET` | Recommended | `""` | Enables zero-network local HS256 JWT verification in `app/auth.py` |
| `STRIPE_SECRET_KEY` | Yes | `sk_test_...` | **Stripe TEST key only** (`sk_test_` or `rk_test_`; live keys fail startup) |
| `STRIPE_PRICE_ID` | Yes | `price_...` | CloudNotes Pro ($20/month) Stripe test price ID |
| `SUPPORTPILOT_URL` | Yes | `http://localhost:8001` | SupportPilot backend base URL |
| `SUPPORTPILOT_KEY` | Yes | `...` | Shared secret matching SupportPilot's `INTERNAL_API_KEY` |
| `LLM_BASE_URL` | Optional | `https://api.groq.com/openai/v1` | OpenAI-compatible endpoint for AI note generation/assist |
| `LLM_API_KEY` | Yes (for AI notes) | `gsk_...` | LLM API key |
| `LLM_MODEL` | Optional | `openai/gpt-oss-120b` | Model ID for AI Copilot note tools |
| `FRONTEND_URL` | Yes in prod | `http://localhost:5173` | Production: `https://cloudnotesai.vercel.app` |
| `CORS_ORIGINS` | Yes in prod | `http://localhost:5173,...` | Production: `https://cloudnotesai.vercel.app` |

### 2. CloudNotes Frontend (`cloudnotes/frontend/.env`)

| Variable | Required | Example | Description |
| --- | --- | --- | --- |
| `VITE_SUPABASE_URL` | Yes | `https://your-project.supabase.co` | Supabase project URL |
| `VITE_SUPABASE_ANON_KEY` | Yes | `...` | Supabase anon key |
| `VITE_API_URL` | Yes | `http://localhost:8000` | CloudNotes backend URL (prod: Render URL) |
| `VITE_TURNSTILE_SITE_KEY` | Optional | `...` | Cloudflare Turnstile site key for auth widget |

> **Vite Build-Time Baking**: Vite embeds `VITE_*` variables into the compiled JS bundle at **build time**, not runtime. Any change to `VITE_API_URL` or other `VITE_*` vars in Vercel requires a fresh **Redeploy**.

### 3. SupportPilot Backend (`supportpilotapp/backend/.env`)

| Variable | Required | Default / Example | Description |
| --- | --- | --- | --- |
| `DATABASE_URL` | Yes | `postgresql://...` | Postgres/Supabase connection string |
| `STRIPE_SECRET_KEY` | Yes | `sk_test_...` / `rk_test_...` | **Stripe TEST key only** (live keys fail startup) |
| `STRIPE_WEBHOOK_SECRET` | Yes | `whsec_...` | Stripe webhook signing secret for `POST /webhooks/stripe` |
| `INTERNAL_API_KEY` | Yes | `...` | Internal service key shared with CloudNotes backend |
| `JWT_SECRET` | Yes | `...` | 32+ byte secret signing SupportPilot staff JWTs |
| `LLM_BASE_URL` | Optional | `https://api.groq.com/openai/v1` | Primary LLM OpenAI-compatible base URL |
| `LLM_API_KEY` | Yes | `gsk_...` | Primary LLM API key |
| `LLM_MODEL` | Optional | `openai/gpt-oss-120b` | Primary model for classification & Q&A |
| `FALLBACK_LLM_BASE_URL` | Optional | `""` | Secondary LLM base URL |
| `FALLBACK_LLM_API_KEY` | Optional | `""` | Secondary LLM API key |
| `FALLBACK_LLM_MODEL` | Optional | `""` | Secondary LLM model |
| `OPENAI_API_KEY` | Optional | `""` | Optional OpenAI fallback key |
| `OPENROUTER_API_KEY` | Optional | `""` | Optional OpenRouter fallback key |
| `EMAIL_PROVIDER` | Optional | `log` | `log` (dev/tests) or `maileroo` (live email delivery) |
| `EMAIL_FROM` | Prod email | `support@yourdomain.com` | Sender address when `EMAIL_PROVIDER=maileroo` |
| `EMAIL_FROM_NAME` | Optional | `CloudNotes Support` | Display name in customer & staff emails |
| `MAILEROO_API_KEY` | Prod email | `""` | Maileroo HTTP API key |
| `MAILEROO_BASE_URL` | Optional | `https://smtp.maileroo.com/api/v2` | Maileroo API base URL |
| `FRONTEND_URL` | Yes in prod | `http://localhost:5174` | Production: `https://supportpilotai.vercel.app` |
| `CLOUDNOTES_FRONTEND_URL` | Yes in prod | `http://localhost:5173` | Production: `https://cloudnotesai.vercel.app` |
| `CORS_ORIGINS` | Yes in prod | `http://localhost:5174,...` | Production: `https://supportpilotai.vercel.app,https://cloudnotesai.vercel.app` |
| `SUPABASE_URL` | Optional | `""` | Used when deleting/managing paired customer auth records |
| `SUPABASE_SERVICE_ROLE_KEY` | Optional | `""` | Admin Supabase key for user management |

### 4. SupportPilot Frontend (`supportpilotapp/frontend/.env`)

| Variable | Required | Example | Description |
| --- | --- | --- | --- |
| `VITE_API_URL` | Yes | `http://localhost:8001` | SupportPilot backend base URL (prod: Render URL) |
| `VITE_CLOUDNOTES_URL` | Optional | `https://cloudnotesai.vercel.app/` | Link back to customer storefront |

---

## Local Setup & Quick Start

1. **Database & Migrations**: Both backends automatically run numbered SQL migrations from `migrations/*.sql` on startup via `run_migrations(pool)` (`cloudnotes/backend/migrations/` `001`–`002`, `supportpilotapp/backend/migrations/` `001`–`017`).
2. **Start all 4 services**:

```powershell
# Terminal 1: SupportPilot Backend (Port 8001)
cd supportpilotapp/backend
.\venv\Scripts\python.exe -m uvicorn app.main:app --port 8001 --reload

# Terminal 2: SupportPilot Frontend (Port 5174)
cd supportpilotapp/frontend
npm install
npm run dev

# Terminal 3: CloudNotes Backend (Port 8000)
cd cloudnotes/backend
uvicorn app.main:app --port 8000 --reload

# Terminal 4: CloudNotes Frontend (Port 5173)
cd cloudnotes/frontend
npm install
npm run dev
```

---

## Creating the First Admin & Staff Accounts

No default passwords exist in the repository. Create your first admin using either method:

1. **CLI Script (`supportpilotapp/backend/scripts/setup_staff.py`)**:
   ```powershell
   cd supportpilotapp/backend
   # Generates a random strong password once per run, or prompt interactively without flags:
   .\venv\Scripts\python.exe scripts/setup_staff.py --generate
   ```
2. **HTTP Bootstrap Endpoint (when zero admins exist in Postgres)**:
   Send `POST /api/auth/register-admin` with header `X-Internal-Key: <INTERNAL_API_KEY>` and body `{"name": "...", "email": "...", "password": "..."}`. Once an admin exists, `register-admin` requires an active admin Bearer token.
3. **Additional Staff**: Generate an admin invitation in SupportPilot **Team & Settings**; the staff member registers via `/login?invite=<token>`.

---

## Stripe Test Mode & Webhook Setup

1. Ensure both backends use **TEST** keys (`sk_test_...` / `rk_test_...`). Live keys are refused at startup.
2. Checkout uses Stripe Test Card `4242 4242 4242 4242`.
3. **Production Webhooks (Stripe Dashboard)**:
   - Add endpoint: `https://<your-supportpilot-backend>.onrender.com/webhooks/stripe`
   - Subscribe to events: `invoice.payment_failed`, `invoice.paid`, `invoice.payment_succeeded`, `charge.dispute.created`, `charge.refunded`, `customer.subscription.deleted`, `customer.subscription.updated`.
   - Copy the signing secret (`whsec_...`) into `STRIPE_WEBHOOK_SECRET` on SupportPilot backend.
4. **Local Webhook Forwarding (Stripe CLI)**:
   ```powershell
   stripe listen --forward-to localhost:8001/webhooks/stripe
   ```

---

## Deploying to Production (Render + Vercel)

### Render (Backends)
- Deploy `cloudnotes/backend` and `supportpilotapp/backend` as Python web services (`uvicorn app.main:app --host 0.0.0.0 --port $PORT`).
- Configure exact production CORS env vars:
  - `cloudnotes/backend`: `FRONTEND_URL=https://cloudnotesai.vercel.app`, `CORS_ORIGINS=https://cloudnotesai.vercel.app`
  - `supportpilotapp/backend`: `FRONTEND_URL=https://supportpilotai.vercel.app`, `CLOUDNOTES_FRONTEND_URL=https://cloudnotesai.vercel.app`, `CORS_ORIGINS=https://supportpilotai.vercel.app,https://cloudnotesai.vercel.app`
- If `RENDER` is set while `FRONTEND_URL` points to `localhost`, both backends emit a loud `CORS CONFIGURATION WARNING` at startup.
- **Cold-Start Keep-Alive**: Configure an external monitor (UptimeRobot / 10-minute cron) to ping `GET /health` on both backends (`{"ok": true}` / `{"status": "ok"}`). Neither `/health` endpoint queries Postgres.

### Vercel (Frontends)
- Deploy `cloudnotes/frontend` and `supportpilotapp/frontend` as Vite apps (SPA rewrites configured in `vercel.json`).
- Set all `VITE_*` variables in Vercel Project Settings, then **Redeploy** so Vite bakes them into the static bundle.

---

## Running Tests & Creating Clean Archives

```powershell
# 1. CloudNotes backend tests
cd cloudnotes/backend
python -m pytest -q

# 2. SupportPilot backend unit/API + 34-scenario policy suite
cd supportpilotapp/backend
.\venv\Scripts\python.exe -m pytest -q

# 3. Full Postgres integration tests (DB locks, advisory locks, orchestrator persistence)
# Set TEST_DATABASE_URL to a disposable test Postgres DB first (never run against production):
$env:TEST_DATABASE_URL="postgresql://..."
.\venv\Scripts\python.exe -m pytest -q

# 4. Real-LLM verification suite (uses configured LLM_API_KEY)
.\venv\Scripts\python.exe -c "import os; os.environ['USE_REAL_LLM']='1'; from app.api.test_suite import run_all_tests; print(run_all_tests(use_real_llm=True))"

# 5. Frontend unit tests, lint & production builds
cd cloudnotes/frontend
node --test src/utils/subscriptionStatus.test.js
npm run lint
npm run build

cd ../../supportpilotapp/frontend
npm run build

# 6. Build a clean source archive (excludes .env*, venv/, node_modules/, dist/, nested zips)
cd ../..
python create_clean_submission_zip.py
```

---

## Key Rotation Checklist

If a `.env` file, archive, or secret is ever exposed, rotate every credential below immediately and update Render / Vercel environment variables:
1. **Stripe Secret Key (`STRIPE_SECRET_KEY`)**: Roll the test key (`sk_test_...` / `rk_test_...`) in Stripe Dashboard → Developers → API keys. Update both backends.
2. **Stripe Webhook Secret (`STRIPE_WEBHOOK_SECRET`)**: Roll the signing secret (`whsec_...`) in Stripe Dashboard → Developers → Webhooks, and update `supportpilotapp/backend`.
3. **Database Password (`DATABASE_URL`)**: Reset the Postgres/Supabase DB password and update `DATABASE_URL` in both backends.
4. **LLM API Keys (`LLM_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `FALLBACK_LLM_API_KEY`)**: Revoke and reissue the Groq/fallback keys in `supportpilotapp/backend` and `cloudnotes/backend`.
5. **Internal Service Key (`INTERNAL_API_KEY` / `SUPPORTPILOT_KEY`)**: Generate a fresh secret (`python -c "import secrets; print(secrets.token_urlsafe(32))"`) and update `SUPPORTPILOT_KEY` (`cloudnotes/backend`) and `INTERNAL_API_KEY` (`supportpilotapp/backend`) together.
6. **Staff Auth Signing Secret (`JWT_SECRET`)**: Generate a fresh 32+ byte secret and update `supportpilotapp/backend` (invalidates all active staff sessions immediately).
7. **Supabase Service Role Key (`SUPABASE_SERVICE_ROLE_KEY`)**: Rotate in Supabase Project Settings → API and update `supportpilotapp/backend`.
