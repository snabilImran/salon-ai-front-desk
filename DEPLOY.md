# 🏠 Phase 7 — Deploying for FREE

ELI10: until now Grace lived on your laptop — when it sleeps, she sleeps,
and every reply crossed your home internet to America and back. Deployment
moves her into a **datacenter in America**: awake 24/7, milliseconds from
Twilio/OpenAI/Deepgram/ElevenLabs, with a permanent address (no more
tunnels, ever).

The free stack:

| Piece | Where | Cost |
|---|---|---|
| Backend (brain, voice, booking) | Render.com free web service (750h/mo = 24/7 for one service) | $0 |
| Frontend (chat widget, admin) | Vercel free (Hobby) | $0 |
| Keep-awake pinger | UptimeRobot free (pings /api/health every 5 min) | $0 |

## Honest free-tier caveats
1. **Sleep**: without the pinger, Render naps after 15 idle minutes and takes
   ~1 minute to wake (a caller during a nap hears an error). The pinger keeps
   her awake around the clock — and 750h/month covers exactly that.
2. **Amnesia on redeploy**: the free disk is wiped on every deploy/restart —
   the brain rebuilds itself on boot (automatic), but **bookings and intake
   records reset**. Fine for a portfolio; a real client gets a free Postgres
   (Neon/Supabase) later.
3. Twilio trial limits remain (trial notice on calls, verified numbers only)
   until the account is upgraded.

## Steps

### 1. Push the repo to GitHub (once)
Create an empty repo on github.com (e.g. `salon-ai-front-desk`), then:
```powershell
cd "C:\Users\PMLS\Documents\VPProjects\AI FRONT DESK BEAUTY AND SALON"
git remote add origin https://github.com/YOUR-USERNAME/salon-ai-front-desk.git
git push -u origin master
```

### 2. Backend on Render
1. https://render.com → sign up with GitHub (no card).
2. New → **Blueprint** → pick your repo. Render reads `render.yaml` and
   proposes the `salon-ai-backend` service.
3. It will ask for the secret env values — paste them from `backend\.env`
   (OpenAI, Deepgram, ElevenLabs + voice id, Twilio ×3, Langfuse ×3).
   Leave FRONTEND_ORIGIN empty for now.
4. Deploy. First build ~5 min. Your permanent backend URL appears:
   `https://salon-ai-backend-XXXX.onrender.com`
5. Test: open `https://...onrender.com/api/health` → `{"status":"ok"}`

### 3. Frontend on Vercel
1. https://vercel.com → sign up with GitHub.
2. Add New → Project → your repo → set **Root Directory = `frontend`**.
3. Environment variable: `NEXT_PUBLIC_API_URL` = your Render URL
   (no trailing slash).
4. Deploy → you get `https://YOUR-APP.vercel.app`
5. Back in Render: set `FRONTEND_ORIGIN` = that Vercel URL (Save → it
   redeploys). This is the CORS handshake.

### 4. Keep her awake
https://uptimerobot.com → free account → Add Monitor → HTTP(s) →
URL = `https://...onrender.com/api/health`, interval 5 minutes. Done.

### 5. Point the phone at the cloud (once, PERMANENT)
```powershell
cd backend
venv\Scripts\python scripts\point_twilio.py https://salon-ai-backend-XXXX.onrender.com
```
No tunnel, ever again. `start_demo.ps1` is now only for local development.

### 6. Victory lap
- Open the Vercel URL → chat, book, attach a form 📎
- Call the Twilio number → Grace answers from the cloud (faster than ever)
- /admin and /admin/analytics work on the Vercel URL too
- Watch traces land in Langfuse

## Updating after code changes
```powershell
git add -A; git commit -m "..."; git push
```
Render and Vercel both auto-redeploy on every push. That's CI/CD, the
simple way.
