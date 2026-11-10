# Gym App

A push / pull / legs gym app with a chat-first screen.

- Google sign-in only.
- A 1,275-exercise library with a GIF for each one, and 134 default staples.
- Four experience levels: Beginner, Little Experienced, Pro and Elite.
- 3-day and 6-day plans that adjust every week (move up, hold, or ease back).
- A guided workout player with rest timers, weight checks ("are you sure?" for a much lighter or heavier weight), personal records and edit-today.
- Recovery days (6-day plan), recovery weeks, break mode (injured, sick, travelling, busy) and streaks.
- Water tracking, an activity heat map and a progress analysis.
- Managed plans: a coach, parent or friend can be invited to follow someone's progress.
- An admin portal (`frontend/admin.html`) with sign-ups, active users, levels, weekly-engine health, invite links, errors and one overall strength-growth average. Only emails listed in `ADMIN_EMAILS` can open it.

## Run locally

Needs Python 3.11, Node 20+ and PostgreSQL.

```powershell
python -m pip install -r requirements.txt
cd frontend; npm install; cd ..

# once: create the database, apply the schema, load the exercises
python -c "import psycopg; psycopg.connect('postgresql://postgres:postgres@localhost:5432/postgres', autocommit=True).execute('create database gym_app')"
$env:FLASK_ENV="development"; $env:DATABASE_URL="postgresql+psycopg://postgres:postgres@localhost:5432/gym_app"
python -m alembic upgrade head
python -m app.gym.loader

# backend (reads .env.dev)
.\run.ps1 -Port 5070

# frontend, in a second window
cd frontend
$env:VITE_API_URL = "http://127.0.0.1:5070"
npx vite --port 5174 --strictPort --host 127.0.0.1
```

Open `http://localhost:5174`. The admin portal is at `http://localhost:5174/admin.html`; set `ADMIN_EMAILS=you@gmail.com` in `.env.dev` and restart the backend. Set `GOOGLE_CLIENT_ID` in `.env.dev` (a Google OAuth Web client with `http://localhost:5174` as an authorized JavaScript origin).

## Tests

```powershell
python -m pytest tests
```

## Layout

- `app/auth` Google sign-in, tokens, account deletion
- `app/gym` exercise database, plans, progression, recovery, streaks
- `app/relationships` managed people (invite links)
- `app/chat` coach chat (placeholder)
- `data/gym` the exercise dataset and its validator
- `frontend` the web app
- `API_REFERENCE.md` every route
- `PENDING_FEATURES.md` planned work that is not built yet

## Running it live

- Health check: `GET /healthz` returns 200 when the database is reachable and the exercises are loaded. Point an uptime monitor (UptimeRobot, Better Stack) at it.
- Error alerts: set the Slack webhook in the environment and every unhandled error is posted with a plain-language likely cause.
- Backups: `scripts/backup_db.sh` writes a compressed `pg_dump` and keeps the newest 30. Run it daily from a scheduler, and also turn on your database host's own automatic backups. Test a restore once.
- Exercise pictures: they are served from `/static/exercisedb_gifs` with a 30-day cache header. To use a CDN, upload that folder to a bucket, put the CDN in front of it, and build the frontend with `VITE_ASSET_URL=https://your-cdn-domain`.
- Security headers: the API sends a strict CSP and (in production) HSTS. For the web app host, `frontend/public/_headers` carries the CSP and HSTS for hosts that read that file (Netlify, Cloudflare Pages). Other hosts need the same headers set in their settings.
- `DEPLOY_FREE.md` a step-by-step free deployment (Oracle free VM, Cloudflare, a domain)

## Licence

All rights reserved. See `LICENSE`.
