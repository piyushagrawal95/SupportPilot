# SupportPilot & CloudNotes — Complete System

A production-grade AI autonomous customer support operations platform designed so that **nobody has to trust the AI**. Built for **CloudNotes** (demo $20/month SaaS) and **SupportPilot** (staff operations control center).

---

## 🌟 Overview of the Two Websites

### 1. CloudNotes (Customer-Facing Website)
- **Frontend Port**: `http://localhost:5173`
- **Backend Port**: `http://localhost:8000`
- **Features**:
  - Small demo note-taking product with modern markdown workspace demo.
  - Customer registration, login, forgot & reset password (via Supabase Auth).
  - Stripe Test Mode subscription checkout ($20/month plan with test card `4242 4242 4242 4242`).
  - Real-time floating AI Chat Widget with streaming responses, status badges (*"Waiting for approval"*, *"Connecting you to Yash from our team"*), and real-time live human agent hand-off.

### 2. SupportPilot (Staff Operations & AI Control Center)
- **Frontend Port**: `http://localhost:5174`
- **Backend Port**: `http://localhost:8001`
- **Features**:
  - Staff authentication with 4 distinct roles (salted PBKDF2 hashed):
    1. **Piyush (Support Manager - Admin)**: `piyush@cloudnotes.com`
    2. **Kashish (Finance Approver)**: `kashish@cloudnotes.com`
    3. **Yash (Support Agent)**: `yash@cloudnotes.com`
    4. **Sonu (Support Agent)**: `sonu@cloudnotes.com`
    5. **Auditor (Compliance Viewer)**: `auditor@cloudnotes.com`
    *(Use standard secure credentials provisioned in PostgreSQL or use the Forgot Password email recovery flow)*
  - **Overview Dashboard**: Tickets today, AI auto-resolved count, waiting for approval, live chats waiting, money refunded against the $500 cap, AI status.
  - **Ticket Directory**: Status filters (`Resolved by AI`, `Waiting for approval`, `Waiting for an agent`, `Needs a human`, `Waiting for customer`, `Closed`), use case filters, full text search.
  - **Ticket Detail**: Chat transcript, Stripe facts, AI understanding, rule explanation, actions taken, step-by-step audit timeline, manual takeover, and spot-check flagging.
  - **Live Chat Hand-off Console**: Available/Away toggle, audio chime on incoming hand-offs, atomic chat accept (prevents race conditions if two agents click at once), real-time live chat with customer.
  - **Approvals Queue**: Review pending refunds > $50 with evidence, approve/reject with reason, email token approval links.
  - **Activity & Audit Log**: Immutable record of every refund, cancellation, and customer email with executor attribution (*"AI on its own"*, *"AI after approval"*, *"Human manually"*).
  - **AI Performance & Trust Metrics**: Numbers showing if the AI can be trusted (autonomous actions, human disagreement rate, money refunded auto vs approved, hand-off reasons breakdown, use case resolution times).
  - **Settings & Governance (Admin only)**: Emergency Kill Switch, Watching Mode toggle, $50 auto-refund limit, $500 daily safety cap, auto mode toggles per use case, team roles management, Stripe connection status.
  - **Automated Test Suite (33 Scenarios)**: 1-click test runner verifying all 5 use cases, adversarial tricks, caps, and hand-offs.
  - **Architecture Decision Log**: Detailed engineering defense of the 10 problems.

---

## 🚀 How to Run the Applications

### Quick Start (4 Terminal Windows)

#### Terminal 1: SupportPilot Backend (Port 8001)
```powershell
cd C:\Users\astrea\Desktop\cloudnotes\supportpilot\supportpilotapp\backend
uvicorn app.main:app --port 8001 --reload
```

#### Terminal 2: SupportPilot Frontend (Port 5174)
```powershell
cd C:\Users\astrea\Desktop\cloudnotes\supportpilot\supportpilotapp\frontend
npm run dev
```
> Open browser at: **`http://localhost:5174`**

#### Terminal 3: CloudNotes Backend (Port 8000)
```powershell
cd C:\Users\astrea\Desktop\cloudnotes\supportpilot\cloudnotes\backend
uvicorn app.main:app --port 8000 --reload
```

#### Terminal 4: CloudNotes Frontend (Port 5173)
```powershell
cd C:\Users\astrea\Desktop\cloudnotes\supportpilot\cloudnotes\frontend
npm run dev
```
> Open browser at: **`http://localhost:5173`**

---

## 🧪 Running the Automated Verification Suite

Run all SupportPilot backend tests (unit/API tests, plus the Postgres integration tests when `TEST_DATABASE_URL` is configured) and the 33 scenario verification suite from the terminal:
```powershell
cd C:\Users\astrea\Desktop\cloudnotes\supportpilot\supportpilotapp\backend
python -m pytest tests/test_30_scenarios.py -v
```
All 33 scenarios pass with 100% accuracy in < 0.6 seconds!

Alternatively, log into SupportPilot at `http://localhost:5174` and click **"Test Suite"** in the sidebar to run the tests live in the UI!

---

## 🔐 Key Rotation Checklist & Environment Notes

### Key Rotation Checklist
If a `.env` file, archive, or secret is ever exposed, rotate every credential below immediately and update Render / Vercel environment variables:
1. **Stripe Secret Key (`STRIPE_SECRET_KEY`)**: Roll the test secret/restricted key (`sk_test_...` / `rk_test_...`) in Stripe Dashboard → Developers → API keys. Update both `cloudnotes/backend` and `supportpilotapp/backend`.
2. **Stripe Webhook Secret (`STRIPE_WEBHOOK_SECRET`)**: Roll the webhook signing secret (`whsec_...`) in Stripe Dashboard → Developers → Webhooks → Signing secret, and update `supportpilotapp/backend`.
3. **Database Password (`DATABASE_URL`)**: Reset the Postgres/Supabase database password and update `DATABASE_URL` in both `cloudnotes/backend` and `supportpilotapp/backend`.
4. **LLM API Keys (`LLM_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `FALLBACK_LLM_API_KEY`)**: Revoke and reissue the Groq key (`gsk_...`) and any configured fallback keys in `supportpilotapp/backend`.
5. **Internal Service Key (`INTERNAL_API_KEY` / `SUPPORTPILOT_KEY`)**: Generate a fresh high-entropy secret (`python -c "import secrets; print(secrets.token_urlsafe(32))"`) and update `SUPPORTPILOT_KEY` in `cloudnotes/backend` and `INTERNAL_API_KEY` in `supportpilotapp/backend` together.
6. **Staff Auth Signing Secret (`JWT_SECRET`)**: Generate a fresh 32+ byte secret and update `supportpilotapp/backend` (invalidates all active staff sessions immediately).
7. **Supabase Service Role Key (`SUPABASE_SERVICE_ROLE_KEY`)**: Rotate in Supabase Project Settings → API and update `cloudnotes/backend` and `supportpilotapp/backend`.

### Frontend Environment Variables (Vite Build-Time Baking)
- Keep only `.env.example` tracked in git (`.env`, `.env.*` are git-ignored).
- Vite bakes `VITE_*` variables into the compiled JavaScript bundle **at build time**, not at runtime. Changing `VITE_API_URL` or any `VITE_*` variable in Vercel requires **triggering a fresh Redeploy** (with build cache cleared if needed) for changes to take effect.

### Production CORS & Frontend URLs (Render)
Set these exact production environment variables on Render (if `FRONTEND_URL` remains `localhost` while `RENDER` is set, both backends log a loud startup `CORS CONFIGURATION WARNING`):
- **`cloudnotes/backend`**:
  - `FRONTEND_URL=https://cloudnotesai.vercel.app`
  - `CORS_ORIGINS=https://cloudnotesai.vercel.app`
- **`supportpilotapp/backend`**:
  - `FRONTEND_URL=https://supportpilotai.vercel.app`
  - `CLOUDNOTES_FRONTEND_URL=https://cloudnotesai.vercel.app`
  - `CORS_ORIGINS=https://supportpilotai.vercel.app,https://cloudnotesai.vercel.app`

### Render Cold-Start Keep-Alive (`/health`)
Render free-tier web services sleep after 15 minutes of inactivity. Configure an external monitor (e.g., UptimeRobot or a 10-minute cron ping) to hit `GET /health` on both backends:
- `https://<your-cloudnotes-backend>.onrender.com/health` → returns `{"ok": true}`
- `https://<your-supportpilot-backend>.onrender.com/health` → returns `{"status": "ok", "service": "SupportPilot AI"}`
- Both `/health` endpoints are strictly in-memory and **do not query the database** (use `/health/db` on SupportPilot only when checking Postgres connectivity manually).
