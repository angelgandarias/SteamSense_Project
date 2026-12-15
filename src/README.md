# SteamSense

Behavioral analytics for your Steam library: a dashboard of your play habits, an AI backlog recommender ("What to Play Next"), and an AI deal evaluator.

```
Browser ── client (Vite SPA, :5173)
             │ REST + JWT
             ▼
           gateway (Node/Express, :3000) ── PostgreSQL: steamsense_auth
             │ HTTP
             ▼
           analytics (Python/FastAPI, :8000) ── PostgreSQL: steamsense_analytics
             └─ Steam API, SteamSpy, CheapShark, Google Gemini
```

All commands below are run from the `src/` folder.

| Folder | Contents | Dependency file |
|---|---|---|
| `client/` | Web client (TypeScript, Tailwind, DaisyUI) | `package.json` |
| `gateway/` | Auth (bcrypt + JWT) and API gateway | `package.json` |
| `analytics/` | Analytics, recommenders, deal evaluator | `requirements.txt` |
| `init-scripts/` | SQL that creates both databases | — |

## Required software

- Docker + Docker Compose (runs PostgreSQL 16)
- Node.js 20+ and npm
- Python 3.12

## External services and API keys

- **Steam Web API key** (required): https://steamcommunity.com/dev/apikey
- **Google Gemini API key** (only for the AI features): https://aistudio.google.com/apikey
- Steam Store, SteamSpy and CheapShark are public and need no key.

## Install dependencies

```bash
cd analytics
python3 -m venv steamsenseVenv          # start.sh expects this name
steamsenseVenv/bin/pip install -r requirements.txt
cd ..
(cd gateway && npm install)
(cd client && npm install)
```

## Environment variables

Copy each `.env.example` to `.env` and fill it in.

**`gateway/.env`**

| Variable | Required | Value |
|---|---|---|
| `DATABASE_URL` | yes | `postgresql://steamsense_user:steamsense_password@localhost:5432/steamsense_auth` |
| `JWT_SECRET` | yes | 32+ characters, e.g. `openssl rand -hex 32` |
| `STEAM_API_KEY` | yes | Your Steam Web API key |
| `PORT` | no | Default `3000` |
| `PYTHON_SERVICE_URL` | no | Default `http://localhost:8000` |

**`analytics/.env`**

| Variable | Required | Value |
|---|---|---|
| `GEMINI_API_KEY` | for AI features | Your Gemini API key |
| `GEMINI_MODEL` | no | Default `gemini-3.8-flash` |
| `GEMINI_FALLBACK_MODELS` | no | Default `gemini-3.5-flash-lite` |
| `DATABASE_URL` | no | Default: local `steamsense_analytics` database |

## Start the services

**All at once (Linux):**

```bash
./start.sh          # Ctrl+C stops everything except PostgreSQL
./start.sh --down   # also stops PostgreSQL on exit
```

**Or one by one, each in its own terminal:**

```bash
docker compose up -d postgres                                  # 1. database
cd analytics && steamsenseVenv/bin/uvicorn main:app --port 8000 # 2. analytics
cd gateway && npm run dev                                      # 3. gateway
cd client && npm run dev                                       # 4. web client
```

Tables are created automatically on first start.

## Access the web client

Open http://localhost:5173, register (email, password, optional Steam ID or profile URL), then click **Sync Steam**. Your Steam profile's game details must be public.

## Access and test the APIs

**Analytics service:** interactive Swagger docs at http://localhost:8000/docs.

**Gateway** (all routes except register/login need `Authorization: Bearer <token>`):

```bash
# health check
curl http://localhost:3000/health

# register and log in (both return a token)
curl -X POST http://localhost:3000/api/auth/register -H "Content-Type: application/json" \
  -d '{"email":"me@example.com","password":"secret","steam_id_64":"76561197960287930"}'
TOKEN=$(curl -s -X POST http://localhost:3000/api/auth/login -H "Content-Type: application/json" \
  -d '{"email":"me@example.com","password":"secret"}' | sed 's/.*"token":"\([^"]*\)".*/\1/')

# sync the library and read the metrics
curl -X POST http://localhost:3000/api/library/sync -H "Authorization: Bearer $TOKEN"
curl http://localhost:3000/api/dashboard/metrics -H "Authorization: Bearer $TOKEN"
```

| Method | Route | Body / query |
|---|---|---|
| POST | `/api/auth/register` | `email`, `password`, `steam_id_64` (optional) |
| POST | `/api/auth/login` | `email`, `password` |
| GET | `/api/user/me` | — |
| PUT | `/api/user/steam-id` | `steam_id` |
| POST | `/api/library/sync` | — |
| GET | `/api/dashboard/metrics` | — |
| GET | `/api/steam/profile` | — |
| POST | `/api/metadata/sync` | — (fetches genres and lengths in the background) |
| POST | `/api/metadata/completion` | — (refines completion stats in the background) |
| GET | `/api/backlog/recommendations` | `?session_hours=` (optional) |
| POST | `/api/backlog/chat` | `message`, `session_hours` (optional) |
| POST | `/api/deals/evaluate` | `query` (game title) |

