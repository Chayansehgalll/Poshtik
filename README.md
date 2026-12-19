# Poshtik — India-first AI nutrition & calorie tracker

A Flask + SQLite web app for tracking Indian meals, with deterministic nutrition science underneath and Google Gemini used only where it adds value (photo/text meal analysis and a context-aware coach). Estimates are clearly labelled, and AI results are validated and reconciled against a curated Indian food database.

## Features

- **Onboarding & personalised targets** — Mifflin–St Jeor BMR, activity-adjusted TDEE, goal/rate-based surplus or deficit, safety calorie floors (1500 kcal men / 1200 kcal women), caps for minors, pregnancy/medical flags, and transparent warnings.
- **Macro & micronutrient targets** — protein from g/kg, fat with lower/upper bounds, carbs as remainder, fibre (14 g/1000 kcal, min 25 g), water (35 ml/kg), and ICMR-NIN 2020-style vitamin/mineral references with RDA/AI/limit kinds.
- **Indian food intelligence** — 160+ curated raw/cooked foods with Hindi names, regional tags and household servings (katori, bowl, glass, roti, piece, plate, tbsp, tsp). User-configurable katori/bowl/glass sizes.
- **Flexible logging** — AI text or photo analysis (Gemini), editable result cards, voice input (Web Speech API), manual food search with unit conversion, quick recent/frequent items, custom foods.
- **AI guardrails** — strict JSON schema, server-side validation, macro/calorie cross-checks, kcal implied by macros preferred on mismatch, ±20% ranges, database matches replace AI numbers, unmatched items labelled `ai_estimate`, response caching and usage logging. The API key never reaches the browser.
- **Daily dashboard** — calorie ring, macro progress, meal sections, micronutrient breakdown (vitamins, minerals, limits), water tracker, edit/delete entries, recent/frequent quick add.
- **Recipes** — deterministic recipe builder with raw/cooked ingredients, per-serving and per-100 g nutrition, portion logging.
- **Progress** — weight logging with 7-day rolling trend, weekly/monthly change, ETA, progress %, Chart.js visualisation.
- **Exercise tracking** — estimate calories burned from walking pace/incline or strength sets, reps and effort, with daily and weekly summaries.
- **Weekly reports** — averages vs targets, logged-day consistency score, fat/protein/fibre and micronutrient gaps (from logged foods only, not a diagnosis), practical suggestions.
- **AI Coach** — chat grounded in your targets, today's log, recent days and weight trend.
- **Exports** — meals CSV, weight CSV, weekly report CSV, full JSON export; account deletion with password + confirmation.
- **Security** — CSRF tokens on every mutation, password hashing, session cookies HttpOnly/SameSite, CSP without inline scripts, login-required data isolation.

## Quick start (uv)

```powershell
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt   # or: uv sync
```

Create `.env` in the project root (see `.env.example`):

```
GEMINI_API_KEY=your_key_here
```

Run the dev server:

```powershell
.venv\Scripts\python.exe run.py
```

Open http://127.0.0.1:5000. The SQLite database and auto-generated secret key live in `instance/`.

Without `GEMINI_API_KEY`, manual logging, recipes, exercise tracking, reports, weight tracking and exports all still work; AI endpoints return a clear configuration message.

### Environment variables

| Variable | Purpose |
| --- | --- |
| `GEMINI_API_KEY` | Enables AI text/photo analysis and the AI coach |
| `GEMINI_MODEL` | Optional model override (default `gemini-3.5-flash-lite`) |
| `SECRET_KEY` | Optional fixed Flask session key (otherwise stored in `instance/.secret_key`) |
| `COOKIE_SECURE` | Set `true` when serving over HTTPS |
| `TURSO_DATABASE_URL` | Hosted Turso database URL (e.g. `libsql://<db>-<org>.turso.io`) — enables persistent storage |
| `TURSO_AUTH_TOKEN` | Turso database token paired with `TURSO_DATABASE_URL` |

## Persistence on Vercel (Turso)

Vercel's filesystem is ephemeral, so the local SQLite file under `/tmp` is lost on cold starts, redeploys and across instances. On Vercel, set `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` so Poshtik uses a hosted libSQL database instead:

```powershell
turso db create poshtik
turso db show poshtik --url          # use as TURSO_DATABASE_URL
turso db tokens create poshtik       # use as TURSO_AUTH_TOKEN
```

Add both variables (plus `GEMINI_API_KEY`, `SECRET_KEY`, and `COOKIE_SECURE=true`) in Vercel → Project → Settings → Environment Variables, then redeploy. Locally, leave Turso variables blank to keep using `instance/annapurna.db`. The schema is created automatically on first connection and the food seed is only re-upserted when it actually changes, keeping cold starts fast.

The app refuses to start on Vercel unless `SECRET_KEY`, `TURSO_DATABASE_URL`, and `TURSO_AUTH_TOKEN` are configured. This prevents accounts and sessions from depending on ephemeral per-instance files.

Switching an existing installation from SQLite to Turso does not copy its existing accounts or logs; the two databases are separate. Migrate any existing data before directing users to the Turso-backed deployment.

## Tests

```powershell
.venv\Scripts\python.exe -m pytest
```

Tests cover BMR/TDEE, deficits/surpluses, safety floors and minor caps, macro/micro targets, unit conversions (katori/bowl/glass/roti/piece + density), recipe math, meal CRUD and daily totals, weight trends and editing, exercise estimates and logs, AI validation/reconciliation with mocked Gemini responses, CSRF/auth isolation, exports, recipes, the Turso adapter/configuration/seed-skip paths and the end-to-end onboarding → log → report flow.

## Project layout

```
run.py
src/
  app.py            app factory, CSRF, security headers, error handlers
  db.py             schema, SQLite/Turso switching and helpers
  turso.py          libSQL HTTP adapter with sqlite3-compatible rows/cursors
  data/foods_seed.py
  services/         nutrition, units, foods, recipes, gemini, tracking
  routes/           auth, onboarding, dashboard, meals, ai, weight, exercise, recipes, reports, settings
  templates/        Jinja templates (landing, auth, app shell, etc.)
  static/           style.css, app.js, self-hosted fonts, logo/favicons, manifest
tests/              pytest suite
instance/           local DB + secret key (git-ignored)
```

## Accuracy & safety notes

- Nutrition figures for foods without a curated reference are marked as estimates. Household measures are approximate; katori/bowl sizes vary by household.
- Calorie and weight predictions use the ~7,700 kcal/kg approximation and are guidance, not medical advice, diagnosis or treatment. Consult a qualified professional for medical conditions, pregnancy, or eating-disorder history.
- Weekly gaps are based only on logged foods that carried that nutrient data; missing data is not proof of deficiency.
