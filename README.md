# Padelak API

Backend for the Padelak padel app (FastAPI + SQLAlchemy + Alembic).

## Live demo

**Try it: [padelak-demo.onrender.com](https://padelak-demo.onrender.com)** (open it on your phone too). Tap a demo account, book a court, pay
with the test card `4242 4242 4242 4242` (payments are fake: no real money moves), shop,
find partners, book a coach, join a tournament.

The demo runs with `ENVIRONMENT=demo`: demo data is created on start and resets whenever the
server restarts; photo uploads are off; the shared demo accounts can't be locked out.

### Putting the demo online (Render, free)

1. Sign up at https://render.com with **"Sign in with GitHub"**.
2. In the Render dashboard: **New + → Blueprint**, pick the **Padelak** repository, click **Apply**.
   Render reads [`render.yaml`](render.yaml), builds the Docker image and starts the demo.
3. After the first build (~5 minutes) the demo is live at `https://padelak-demo.onrender.com`
   Every push to `main` redeploys it.

Free plan: the server sleeps after ~15 minutes without visitors, and the first visit then
takes about a minute to wake it up (with fresh demo data).

## Design

### Wireframes: Excalidraw

The app started as a low-fi sketch in [Excalidraw](https://excalidraw.com): one phone screen
per feature, blue arrows showing where each screen opens from, and notes on the key rules
(one checkout for courts, shop and coaches; tournament winners' ratings go up automatically).

**[Open the sketch in Excalidraw](https://excalidraw.com/#json=PbHyqK1zTIZqU8uWJ30Dh,09Akd8ME2Kjs-swTwxOMsg)** (read-only link: you can look around and make your own copy)

![Padelak wireframes made in Excalidraw](docs/design/excalidraw-wireframes.png)

### Figma

The 8 Excalidraw screens were turned into Figma frames (phone screens, notes box and
navigation arrows) with a small custom Figma plugin, **Padelak Wireframes**, built for this
project.

**[Open the design in Figma](https://www.figma.com/design/A9OlfLirimqIeaF4JqVkcQ/Padelak---app-wireframes?node-id=1-2)**

![Padelak wireframes in Figma](docs/design/figma-wireframes.png)

### From sketch to app

What the same screens look like in the live demo (black and green theme, with the club's own
photos and videos as backgrounds):

| Home | Courts near me | Tournaments |
|---|---|---|
| ![Home screen](docs/screenshots/home.png) | ![Courts near me](docs/screenshots/courts.png) | ![Tournaments](docs/screenshots/tournaments.png) |

## Tools used

| Area | Tools |
|---|---|
| Planning & design | Pen and paper (feature list), [Excalidraw](https://excalidraw.com) (wireframes), [Figma](https://www.figma.com) + a custom Figma plugin |
| Language | Python 3.14 (Anaconda) |
| Backend framework | [FastAPI](https://fastapi.tiangolo.com), Uvicorn |
| Data & validation | Pydantic v2, pydantic-settings |
| Database | SQLAlchemy 2, Alembic (migrations), SQLite (development & demo), PostgreSQL (production) |
| Security | bcrypt (password hashing), PyJWT (login tokens), login lockout, HMAC-signed payment webhooks |
| Payments | Fake payment provider for development & demo; Paymob (Egypt, Visa) planned |
| Test web app | HTML, CSS and plain JavaScript (no framework) |
| Testing | pytest + httpx (156 automated tests), Playwright with Microsoft Edge (clicking through the app like a user) |
| Packaging & hosting | Docker, [Render](https://render.com) (live demo), Git & [GitHub](https://github.com) |
| Editor & AI | Visual Studio Code, [Claude Code](https://claude.com/claude-code) (AI pair programmer) |

## Run locally (Windows, no Docker needed)

```powershell
# one time
C:\Users\DELL\anaconda3\python.exe -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# create / update the database (SQLite file padelak.db)
.\.venv\Scripts\alembic.exe upgrade head

# start the API
.\.venv\Scripts\uvicorn.exe app.main:app --reload
```

**Try the app:** open http://127.0.0.1:8000 (redirects to `/app/`). It's a phone-sized test
web app (`web/index.html`) with every screen from the wireframes: Home, Book court, Find
partners, Coaches, Shop, Tournaments, Checkout and Me. Use the demo accounts on the login
screen (run `python -m app.cli seed-demo` first) and the test card 4242 4242 4242 4242.
It's only served when `ENVIRONMENT` isn't `production`; the real mobile app will replace it.

Open http://127.0.0.1:8000/docs to try every endpoint (admin and court-owner tools too). Use **Authorize** with your
email as `username` to log in.

## Run with Docker + PostgreSQL

```powershell
docker compose up --build
```

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Tests use an in-memory SQLite database by default. To run them against PostgreSQL (do this
before going live), point `TEST_DATABASE_URL` at an **empty, throwaway** database:

```powershell
docker compose up -d db
docker compose exec db createdb -U padelak padelak_test
$env:TEST_DATABASE_URL = "postgresql+psycopg://padelak:padelak@localhost:5432/padelak_test"
.\.venv\Scripts\python.exe -m pytest -q
```

## Endpoints (Phase 1)

| Method | Path | What it does |
|---|---|---|
| GET | `/health` | Is the API up? |
| POST | `/auth/register` | Sign up as `player`, `court_owner` or `coach` |
| POST | `/auth/login` | Form: `username` (email) + `password` → bearer token |
| GET | `/me` | My profile |
| PATCH | `/me` | Update name, gender, city, location |
| POST | `/me/photo` | Upload profile photo (jpg/png/webp, max 5 MB) |

Rating (1.0–7.0) and matches played can't be edited by users; the system updates them.

## Courts & reservations (Phase 2)

Demo data for development: `.\.venv\Scripts\python.exe -m app.cli seed-demo`
(creates 2 clubs / 3 courts in Cairo; owner login `owner@padelak.dev` / `demo12345`).

**Court owners** (role `court_owner`; admins can manage all clubs):

| Method | Path | What it does |
|---|---|---|
| POST | `/my/clubs` | Add a club (location, opening hours, e.g. `08:00`–`02:00`) |
| GET | `/my/clubs` | My clubs with their courts |
| PATCH | `/my/clubs/{id}` | Edit a club (or hide it with `is_active: false`) |
| POST | `/my/clubs/{id}/courts` | Add a court with its price per hour |
| PATCH | `/my/courts/{id}` | Change price, name, indoor, hide/show |
| GET | `/my/clubs/{id}/reservations?date=` | Bookings for one business day |

**Players:**

| Method | Path | What it does |
|---|---|---|
| GET | `/courts?lat=&lng=&radius_km=` | Courts near me, closest first, with `matches_today` |
| GET | `/courts/{id}` | Court + club details |
| GET | `/courts/{id}/availability?days=7&duration_minutes=90` | Free start times per day |
| POST | `/reservations` | Book: holds the slot as `pending_payment` for 15 min |
| GET | `/me/reservations?when=upcoming\|past` | My bookings |
| POST | `/reservations/{id}/cancel` | Cancel my booking |

Rules: bookings start on :00 or :30, last 60/90/120 min, must fit in opening hours, at
most 14 days ahead, max 3 unpaid holds per player. Prices are in **piasters**
(100 = 1 EGP). Times are returned in the club's local time (Cairo by default).

## Checkout & payments (Phase 3)

All payments go through one checkout. Prices are in piasters (90000 = 900 EGP).

| Method | Path | What it does |
|---|---|---|
| POST | `/me/payment-methods/setup` | Get the provider page URL where the player enters their card |
| GET | `/me/payment-methods` | Saved cards (brand, last 4, default) |
| POST | `/me/payment-methods/{id}/default` | Make a card the default |
| DELETE | `/me/payment-methods/{id}` | Remove a card |
| POST | `/checkout` | `{"items":[{"kind":"court_reservation","id":12}]}` → order with total |
| POST | `/orders/{id}/pay` | Pay with the default card (or `payment_method_id`) |
| GET | `/orders/{id}`, `/me/orders` | Order status |
| POST | `/webhooks/payments/{provider}` | Called by the payment provider (signature checked) |

**Card numbers never reach Padelak.** The player types them on the provider's page;
the provider sends us a signed webhook with a token + last 4 digits.

Booking flow: `POST /reservations` (slot held 15 min) → `POST /checkout` → `POST /orders/{id}/pay`
→ booking `confirmed`. Paid bookings can be cancelled with a full refund up to 24 hours
before the start (`REFUND_CUTOFF_HOURS`).

**Development uses a fake provider** (`PAYMENT_PROVIDER=fake`, the default). Open the
`redirect_url` from `/me/payment-methods/setup` in a browser, or POST to
`/fake-provider/card-setup`. Test cards (any future expiry, any CVC):

| Card | Result |
|---|---|
| 4242 4242 4242 4242 | Visa, succeeds |
| 5555 5555 5555 4444 | Mastercard, succeeds |
| 4000 0000 0000 0002 | Declined |
| 4000 0000 0000 9995 | Insufficient funds |

The fake provider is refused in production. Paymob plugs in as another
`PaymentProvider` in `app/payments/` (see `base.py`).

## Online shop (Phase 4)

Padelak runs the shop (admins manage products). Each product has **variants** (sizes like
`42` or `M`, or `Standard` for rackets), each with its own stock.

| Method | Path | What it does |
|---|---|---|
| GET | `/shop/products?category=rackets\|wear\|shoes&q=&sort=` | Shop grid |
| GET | `/shop/products/{id}` | Product page with photos and sizes |
| GET | `/cart` | My cart with subtotal, delivery fee and total |
| PUT | `/cart/items/{variant_id}` | `{"quantity": 2}`: add or change quantity |
| DELETE | `/cart/items/{variant_id}` | Remove from cart |
| POST | `/cart/checkout` | `{"address", "city", "phone"}` → order, then `POST /orders/{id}/pay` |

**Admin:** `POST /admin/shop/products` (with variants), `PATCH /admin/shop/products/{id}`,
`POST /admin/shop/products/{id}/variants`, `PATCH /admin/shop/variants/{id}` (stock),
`POST /admin/shop/products/{id}/images`, `GET /admin/shop/orders?shipping_status=to_ship`,
`POST /admin/shop/orders/{id}/shipping` (`shipped` → `delivered`),
`POST /admin/shop/orders/{id}/cancel` (refund + restock, before shipping only).

Stock is taken **when payment starts**, in one database step, so two buyers can never both
get the last item; it is put back if the card is declined. The cart empties after payment.
Delivery is a flat fee (`SHOP_DELIVERY_FEE_PIASTERS`, default 50 EGP).

## Book a coach (Phase 5)

Coaches (role `coach`) manage their own profile. Their price **includes the court**: the
coach arranges it at their club. Sessions follow the same rules as court bookings (15-min
unpaid hold, paid through checkout, refund up to 24 h before).

**Coaches:**

| Method | Path | What it does |
|---|---|---|
| PUT | `/my/coach-profile` | Bio, experience, price per hour, clubs you teach at |
| PUT | `/my/coach-profile/availability` | Weekly hours per club, e.g. Tue 16:00–20:00 at Club A |
| GET | `/my/coach-profile` | My profile, rating and hours |
| GET | `/my/coach-profile/sessions?when=upcoming\|past` | Who booked me |

**Players:**

| Method | Path | What it does |
|---|---|---|
| GET | `/coaches?club_id=&min_rating=` | Coach cards, best rated first ("Rating 4.8 / 5") |
| GET | `/coaches/{id}` | Coach page with bio, hours, latest reviews |
| GET | `/coaches/{id}/availability?days=7&duration_minutes=60` | Free times per day (with club) |
| POST | `/coach-sessions` | Book: held 15 min → pay via `/checkout` with `kind: coach_session` |
| GET | `/me/coach-sessions` | My sessions |
| POST | `/coach-sessions/{id}/cancel` | Cancel (refund if paid, ≥ 24 h before) |
| POST | `/coaches/{id}/reviews` | 1–5 stars, only after a finished paid session; again = update |
| GET | `/coaches/{id}/reviews` | All reviews |

A court booking and a coach session can be paid together in one checkout.
Demo coaches: `coach1@padelak.dev`, `coach2@padelak.dev` / `demo12345` (via `seed-demo`).

## Find partners (Phase 6)

Players appear in search **only if they turn on** `open_to_play` (`PATCH /me`). Others see
their name, photo, gender, rating and **distance**, never their exact location or email.
All endpoints need login. Location comes from `lat`/`lng` or the player's saved location.

| Method | Path | What it does |
|---|---|---|
| GET | `/partners/players?category=women\|men\|mixed\|friends&radius_km=&min_rating=` | Players open to play, closest first |
| GET | `/partners/games?category=&mode=casual\|tournament` | Open games ("Group of 4 – mixed, needs 1 more") with `can_join` / `why_not` |
| POST | `/partners/games` | Post a game (club, time, 2 or 4 players, rating range, note) |
| GET | `/partners/games/{id}` | One game |
| POST | `/partners/games/{id}/join` \| `/leave` \| `/cancel` | Join / leave / cancel (creator) |
| GET | `/me/games` | Games I'm in |
| POST | `/invitations` | "Invite to play" (optionally into one of your games) |
| GET | `/me/invitations?box=received\|sent&pending_only=` | Inbox |
| POST | `/invitations/{id}/accept` \| `/decline` \| `/cancel` | Accepting a game invite joins the game |

Rules: women's / men's games by gender; **mixed** = half women, half men; rating range
optional; the last spot can't be taken twice; full, cancelled and started games aren't listed.
Demo players: `player1@padelak.dev` … `player4@padelak.dev` / `demo12345`.

## Tournaments (Phase 7)

Teams of 2. The **captain** (who registers the team) pays for both through checkout:

| Payment | Amount | When | Checkout item |
|---|---|---|---|
| Deposit | 100 EGP × 2 players | When registering (spot held 15 min) | `{"kind":"tournament_deposit","id":<team id>}` |
| Balance | (price − 100) × 2 | Before `balance_due_at` | `{"kind":"tournament_balance","id":<team id>}` |

Withdrawing (captain, or the partner declining) is allowed until registration closes, with a
full refund. Cancelling a tournament refunds every team. The partner must be a player who is
open to play; categories: open / women / men / mixed (one woman + one man); optional rating limits.

| Method | Path | What it does |
|---|---|---|
| GET | `/tournaments?which=upcoming\|finished` | Tournament cards (prize, fee, spots left) |
| GET | `/tournaments/latest-winners` | "Last winners" podium |
| GET | `/tournaments/{id}` | Details, registered teams, podium |
| POST | `/tournaments/{id}/teams` | "Join with partner" `{"partner_id": 7}` |
| GET | `/me/tournaments` | My teams and what's left to pay |
| POST | `/tournament-teams/{id}/withdraw` | Withdraw / decline (refund) |
| GET | `/me/rating-history` | Why my rating changed |

**Admin:** `POST /admin/tournaments`, `PATCH /admin/tournaments/{id}`,
`GET /admin/tournaments/{id}/teams` (payment status), `POST /admin/tournaments/{id}/cancel`,
`POST /admin/tournaments/{id}/results` `{"first_team_id", "second_team_id", "third_team_id"}`.
Results can be entered once, after the start. **Ratings go up automatically:** 1st +0.3,
2nd +0.2, 3rd +0.1, max 7.0 (`TOURNAMENT_RATING_POINTS`).

Find partners can be linked to a tournament: post a game with `tournament_id`, and search
`GET /partners/games?tournament_id=...`.

## Home, search & court ratings (Phase 8)

| Method | Path | What it does |
|---|---|---|
| GET | `/home?lat=&lng=` | Greeting, next match ("Sat 7 PM, Court A, 2 km away"), to-do counts, featured tournament, home photos/videos + logo |
| GET | `/search?q=` | "Search...": courts/clubs, coaches, products, tournaments (5 each) |
| POST | `/courts/{id}/reviews` | 1–5 stars, only after a paid booking on that court has finished |
| GET | `/courts/{id}/reviews` | Court reviews (`rating_avg` / `rating_count` also on court lists) |

"Matches played" on the profile = finished paid court bookings + full partner games that
have started (recounted when `/me` or `/home` is opened).

## Going live checklist

1. **Server & database:** a Linux server (or a container platform) with Docker, and a managed
   PostgreSQL. Set `DATABASE_URL=postgresql+psycopg://user:pass@host:5432/padelak`.
2. **Secrets in the environment (never in git):**
   - `ENVIRONMENT=production` (the app refuses to start with unsafe settings)
   - `JWT_SECRET` (48+ random characters: `python -c "import secrets; print(secrets.token_urlsafe(48))"`)
   - `PAYMENT_PROVIDER=paymob` + Paymob keys and `PAYMENT_WEBHOOK_SECRET` (once Paymob is added)
   - `CORS_ORIGINS=["https://your-web-app"]` if a web front end calls the API
3. **HTTPS:** put Caddy / Nginx / the platform's load balancer in front (TLS), forwarding to port 8000.
4. **Media:** `media/` must be a persistent volume (profile photos, product photos). Page media
   ships inside the image and is synced on start.
5. **Start:** `docker compose up -d --build` runs migrations, syncs page media, starts 2 workers
   (`WEB_WORKERS`). Then create the first admin: register, then
   `docker compose exec api python -m app.cli make-admin you@example.com`.
6. **Monitoring:** point an uptime check at `GET /health` (503 if the database is down).
7. **Backups:** daily PostgreSQL backups (managed databases do this) + the media volume.

Login protection: 10 wrong passwords for one email blocks it for 15 minutes (per server
process; move to Redis if you run several servers).

**Migrations note:** on SQLite, autogenerate writes boolean defaults as `sa.text('1')`,
which PostgreSQL rejects. Change them to `sa.true()` / `sa.false()` before committing.

## Page photos and videos

Each app screen has a folder in `media/pages/`:

| Folder | Screen |
|---|---|
| `home` | Home |
| `courts` | Courts near me |
| `partners` | Find partners |
| `shop` | Online shop |
| `coaches` | Book a coach |
| `tournaments` | Tournaments |
| `checkout` | Checkout |
| `profile` | My profile |
| `branding` | Logo |
| `general` | Shown on any screen that has no media of its own |

**To add or change media:** put the file (jpg, png, webp, mp4, webm) in the right
folder, then run:

```powershell
.\.venv\Scripts\python.exe -m app.cli sync-page-media
```

Files show in name order, so prefix them `1-`, `2-`, ... to control order. Deleting a file
and syncing again removes it. Admins can also upload through `POST /admin/pages/{page}/media`.

| Method | Path | What it does |
|---|---|---|
| GET | `/pages` | All media grouped by screen (load once when the app starts) |
| GET | `/pages/{page}/media` | One screen's media; falls back to `general` (`fallback: true`) |
| POST | `/admin/pages/{page}/media` | Admin: upload a photo (≤10 MB) or video (≤50 MB) |
| PATCH | `/admin/pages/media/{id}` | Admin: change title, order, hide/show |
| DELETE | `/admin/pages/media/{id}` | Admin: delete it (and its file) |

## Admin

Admins can't sign up through the API. Register normally, then:

```powershell
.\.venv\Scripts\python.exe -m app.cli make-admin someone@example.com
```

## Adding a database change

1. Edit or add a model in `app/models/` (and import it in `app/models/__init__.py`).
2. `.\.venv\Scripts\alembic.exe revision --autogenerate -m "describe the change"`
3. Check the generated file in `alembic/versions/`, then `alembic upgrade head`.

## Project layout

```
app/
  main.py          FastAPI app, routers, /media static files
  core/config.py   settings (env vars / .env)
  core/security.py password hashing + JWT
  db.py            database engine + session
  deps.py          current user, role checks
  models/          database tables
  schemas/         request / response shapes
  routers/         HTTP endpoints (thin)
  services/        business logic + file storage
alembic/           database migrations
tests/
```
