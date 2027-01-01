# plan.md: Local Services Directory

A website where people in Bangladesh find plumbers, electricians, gas cylinder suppliers and other local services. Guests see provider names. Logged-in users can reveal phone numbers. Users contribute providers, and an admin calls each number before it is published. Official emergency numbers are open to everyone.

## Goal and launch

This site will be deployed for public welfare. The GitHub repository stays private for now. Before making it public, check for secrets and add a license.

1. **[HUMAN]** Start the slow items early: domain, SMS gateway, legal advice on storing phone numbers (Phase 7).
2. Build the core (Phase 1).
3. Harden: abuse limits and privacy tests (Phases 2 to 4).
4. Add Bangla (Phase 5).
5. Pilot one thana with 50 to 100 verified providers (Phase 6).
6. Deploy and run the launch check (Phases 7 and 8).

- [ ] **[HUMAN]** Plan the running costs: server, domain and SMS.
- [ ] **[HUMAN]** Decide who makes the verification calls.

## How to work with this plan

1. Do one phase at a time, in order. Start with the first phase that has unticked boxes.
2. Before coding, say which files you will change. Keep changes inside the phase.
3. Write or update tests with each behavior. Run `python manage.py test` before calling a phase done.
4. Tick the finished boxes in this file, commit (never with a co-author line), summarize in a few lines, then **stop and wait for me**.
5. Tasks marked **[HUMAN]** are mine. Ask me for the result. Do not invent it.
6. If the code and this plan disagree, tell me before changing either.

## Rules that must never break

1. The server never sends a phone number to a guest, in any page, JSON response, error message or log. The one exception is `EmergencyContact`: official public numbers, added only by superusers.
2. Public pages start from the `published()` query. They never load `ProviderPhone`.
3. A provider becomes public only when an admin sets it to Published, after phoning them and hearing that they agree. It needs at least one service area and a number.
4. Changing a published provider's name or number sends it back to `pending`.
5. A duplicate submission shows the same thank-you message as a new one.
6. Text typed by contributors in "Area not listed" is never shown publicly.
7. Secrets come from environment variables. Never commit `.env`, a database file or a real person's number.
8. Do not run commands on the production server, push to GitHub or send real SMS unless I ask for it in that session.

## Branches

`main` always works. Create a branch only when you start its work, merge it into `main` when tests pass, then delete it.

| Order | Branch | Covers | State |
| --- | --- | --- | --- |
| 1 | `feature/models` | Phase 1: project app, `User`, models, `load_areas` | Merged |
| 2 | `feature/admin-verification` | Phase 1: admin, django-otp, setting the status by hand | Merged |
| 3 | `feature/search` | Phase 1: search, provider page, dropdowns | Merged |
| 4 | `feature/login` | Phase 1: phone, Google and email login | Merged |
| 5 | `feature/reveal-number` | Phase 1: reveal with limits | Not needed: built in `feature/search` |
| 6 | `feature/add-provider` | Phase 1: contribution form | Merged |
| 7 | `feature/emergency-contacts` | Phase 1: emergency contacts card, page and admin | Built, not merged yet |
| 8 | `feature/report-and-remove` | Phase 1: reports, owner removal, `purge_old` | Next |
| 9 | `refactor/services-layer` | Phase 2 | |
| 10 | `feature/pages-design` | Phase 3 | |
| 11 | `feature/abuse-protection` | Phase 4 | |
| 12 | `feature/bangla` | Phase 5 | |
| 13 | `feature/real-data` | Phase 6 | |
| 14 | `chore/deployment` | Phase 7 | |

Tests for each feature go in the same branch.

## Stack

| Layer | Choice |
| --- | --- |
| Backend | Python 3.12 or newer (3.14 used locally), Django 5.2 LTS |
| Pages | Django templates, plain CSS, small plain JavaScript |
| Database | PostgreSQL in production, SQLite for quick local work |
| Limits | Counted in the database. Redis is not used yet |
| Admin security | django-otp (password plus authenticator code) |
| Server | Ubuntu 24.04, Gunicorn, systemd, Caddy, WhiteNoise |

Do not add React, HTMX, a map, GPS, Docker, Celery or a REST API. A mobile app comes later (Phase 9), so keep business rules in `directory/services.py`, not in views.

## Layout

| Folder | Contents |
| --- | --- |
| `backend/` | Django: `manage.py`, `config/`, `requirements.txt`, `directory/` (the app), `data/` (area list), later `deploy/` |
| `frontend/` | `templates/` (HTML) and `static/` (CSS, JavaScript, images) |
| `design/` | Exports of the Figma screens and cards, for reference |

Paths in this plan such as `directory/services.py` are inside `backend/`.

## Commands

Run from the project root.

```bash
python -m venv .venv
. .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
export DEBUG=1                    # PowerShell: $env:DEBUG="1"
cd backend
python manage.py runserver
python manage.py test
python manage.py migrate                      # after every merge that adds a migration
python manage.py load_areas data/areas.csv    # divisions, districts, thanas and areas
python manage.py demo_data                    # made-up providers, local only (--clear removes them)
python manage.py createsuperuser              # first admin
python manage.py addstatictoken EMAIL         # one-time admin code, also if locked out
```

- `DEBUG=1` is needed locally. Without it, settings require `SECRET_KEY` and force HTTPS.
- Django turns `settings.DEBUG` off inside tests, so any test that requests a phone code must patch `directory.services.send_sms`.
- SQLite ignores row locks. Test reveal limits on PostgreSQL too, by setting `DB_NAME`, `DB_USER` and `DB_PASSWORD`.

## Specification

### Who can do what

| Action | Guest | User | Admin |
| --- | --- | --- | --- |
| Browse published names, categories and areas | Yes | Yes | Yes |
| See emergency contacts with numbers | Yes | Yes | Yes |
| Add or change emergency contacts | No | No | Superuser only |
| Reveal a published number | No | Yes, limited | Yes |
| Submit or report a provider | No | Yes | Yes |
| See pending entries, verify, edit, suspend | No | No | Yes |

Anyone can remove their own listing by entering a code sent to the listed number. No account is needed.

### Listing status

| Status | Meaning | Public |
| --- | --- | --- |
| pending | Waiting for a call | No |
| follow_up | No answer or missing details | No |
| published | Verified, with consent | Yes |
| suspended | Reported and under review | No |
| rejected | Wrong, fake or refused | No |
| removed | Provider asked to be taken down | No |

### Tables (app: `directory`)

| Model | Fields |
| --- | --- |
| User | phone (unique, optional), email (unique, optional), at least one required, name, is_active, is_staff, created_at |
| LoginCode | sent_to (email or phone), code_hash, ip, tries, used, created_at |
| Category | name_en, name_bn, is_active |
| Area | name_en, name_bn, level (division, district, thana, area), parent, is_active |
| Provider | public_id (random UUID), display_name, status, categories, base_area, areas (every place served, base included), shop_address, suggested_area, relation, submitted_by, verified_by, verified_at, consent_at, created_at, updated_at |
| ProviderPhone | provider, number (unique), is_primary |
| Submission | user, created_at (counts form uses for the daily limit) |
| PhoneReveal | user, provider, ip, created_at |
| Report | provider, user, reason, resolved, created_at |
| EmergencyContact | name, number, details, position, is_active |

The custom `User` model must exist before the first migration.

### Routes

| Route | Access | Purpose |
| --- | --- | --- |
| `/` | Public | Landing page and search |
| `/areas/?parent=` | Public | JSON for the dropdowns |
| `/p/<uuid>/` | Public | Provider page, no number |
| `/search/`, `/search/<service>/` | Public | Choose a service, then a location |
| `/search/<service>/results/` | Public | Provider names, no numbers |
| `/search/emergency-contacts/` | Public | Official emergency numbers, no login needed |
| `/p/<uuid>/reveal/` | User, POST | Show the number |
| `/p/<uuid>/report/` | User, POST | Report a problem |
| `/add/` | User | Contribution form |
| `/login/`, `/verify/`, `/logout/` | Public | Login by phone code, Google or email |
| `/remove/` | Public | Owner removes a listing |
| `/privacy/`, `/terms/` | Public | Legal pages |
| `/admin/` | Admin | Verification and management |

### Search

Location is chosen by dropdown: division, then district, then thana or upazila. "Nearby" means "serves this area".

If nothing is found, a large message in the middle of the page says nobody has submitted that service there yet.

1. Show providers who serve the chosen area.
2. Then show those who cover the whole thana.
3. If there are none, show others in the same thana under a clear label.

### Contribution form

| Field | Rule |
| --- | --- |
| Provider name | Required. Reject hidden phone numbers |
| Phone | Required. Accept Bangla digits, spaces and dashes. Store as `+8801XXXXXXXXX` |
| Categories | One or more |
| Division, district, thana | Required |
| Base area | Where they are based: an area of the thana, or a typed area. Not asked when the thana has no areas |
| Service areas | Optional. Up to 5 other places: areas of the thana, "Whole thana", or other thanas of the district |
| Shop address | Optional. Most freelancers have none. Reject hidden phone numbers |
| How do you know them? | Used their service, neighbor or friend, I am the provider |

### Limits

| Action | Limit |
| --- | --- |
| Reveals per user | 10 providers a day, 30 a week. Reopening one within 24 hours is free |
| Codes per phone number or email | 3 an hour, 5 a day |
| Codes per IP | 10 an hour in the starter. Phase 4 changes this |
| All codes | `CODE_DAILY_CAP` a day, default 500 |
| Wrong code tries | 5, then the code stops working |
| Code lifetime | 5 minutes, stored as a hash, single use |
| Submissions and reports | 5 a day each, per user |

---

## Current focus

Phase 1. What is left: reports, owner removal and `purge_old` (`feature/report-and-remove`), the order of search results, and the real emergency numbers.

## Done: desktop landing page

- [x] Django skeleton in `backend/`, placeholder page and CSS in `frontend/`.
- [x] **[HUMAN]** Export the Figma desktop landing sections to `design/Desktop/`. Only the logo and icons cut from their SVGs are kept, in `frontend/static/images/`. Figma: https://www.figma.com/design/y5Q5JQ4TZiqornCbCQ4TT7/Nearby-Provider-website
- [x] Build the desktop landing page to match the design.

**Done when:** `/` looks like the Figma desktop landing frame.

## Phase 0. Project setup

- [x] Check whether `manage.py` exists. If it does, the starter (`nearby-services-starter.zip`) is already here.
- [x] Create `CLAUDE.md` with the sections "Rules that must never break" and "Commands", plus a line pointing to this file.
- [x] Make sure `.gitignore` covers `.venv`, `.env`, `db.sqlite3`, `staticfiles` and `__pycache__`.
- [x] Run `git init` if needed and make the first commit.

**Done when:** `git status` is clean and no secret or database is tracked.

## Phase 1. Working core

**If the starter is here:** run the tests and expect 11 to pass. Compare the code with the specification, list any differences, tick the boxes that hold, and do not rewrite working code.

**If the folder is empty:** build the items in this order.

- [x] Project `config`, app `directory`, custom `User`, first migration.
- [x] Remaining models, and `load_areas` for a CSV with `division,district,thana,area`.
- [x] Admin with django-otp. Run `addstatictoken` for the first admin before enforcing codes, to avoid a lockout.
- [x] Search, provider page and dropdown JavaScript.
- [ ] Order the results as described in "Search". They are alphabetical for now.
- [x] Login by phone code, Google or email. With `DEBUG` on, print codes instead of sending them. Block staff from this login.
- [x] Decide how Google and email login work: our own code in `directory/services.py`, with an emailed code and no password.
- [x] Reveal, with the user row locked by `select_for_update`. Built in `feature/search`.
- [x] Contribution form.
- [x] Emergency contacts: a card on the search page. Not in the contribution form.
- [ ] **[HUMAN]** Add the real emergency numbers in the admin, and call or check each one against an official source.
- [x] Admins call by phone and set the status by hand. Calls are not recorded. Publishing saves who did it and when (`verified_by`, `verified_at`, `consent_at`).
- [ ] Reports, owner removal, and `purge_old` for unconsented entries older than 30 days.
- [ ] Tests for every rule in "Rules that must never break".

**Done when:** I can submit, verify, publish, find, reveal, report and remove one listing on my computer.

## Phase 2. Shared rules in one place

- [x] Keep reveal and submission in `directory/services.py`.
- [ ] Put owner removal there too.
- [ ] Keep views thin: read input, call the service, render the result.
- [ ] Keep behavior the same. Existing tests must pass without being weakened.

**Done when:** no limit or status rule is decided inside a view.

## Phase 3. Landing page and design

- [ ] **[HUMAN]** Give the site name, and a logo if there is one. Working name: "Nearby Services".
- [x] Landing page: headline, search form near the top, how it works in 3 steps, category links and an "Add a provider" link. The Figma design decides the landing layout.
- [x] Results list, provider page, forms and messages in one consistent style.
- [ ] 404 and 500 pages in the same style.
- [x] Keep the chosen dropdown values after a search and after a form error.
- [x] Do not show the date a number was last checked on public pages. Never use "Trusted" or "Recommended".
- [ ] Privacy and terms pages with placeholder text, linked in the footer.
- [ ] Accessibility: labels on every field, visible focus, readable contrast, large tap targets.

**Done when:** every page works at 360 px wide with no sideways scrolling, and an invalid contribution form keeps what the user entered.

## Phase 4. Abuse protection and failures

- [x] If the SMS gateway or email fails, delete the saved code and show "We couldn't send the code. Try again." No 500 error.
- [ ] Many Bangladeshi mobile users can share one IP. Raise the IP limit to 30 an hour and require a CAPTCHA after 10. Ask me which CAPTCHA service to use.
- [ ] Count login code requests under a lock. Requests sent at the same moment can slip past the limit now.
- [ ] Throttle failed admin passwords: 5 per account and IP in 15 minutes.
- [ ] Record when an admin opens a provider's page, with admin, provider and time.
- [ ] When 3 different users report the same published listing, set it to `suspended` for review. Never delete it.
- [ ] Add a concurrency test on PostgreSQL proving parallel reveals cannot pass the limit.

**Done when:** each item has a test and all tests pass on SQLite and PostgreSQL. The concurrency test may skip on SQLite.

## Phase 5. Bangla and English

- [ ] Use Django translations for all text, with a language switch in the menu. Bangla is the default.
- [ ] Show `name_bn` for areas and categories in Bangla, falling back to `name_en`.
- [ ] Extend `load_areas` to accept optional `district_bn,thana_bn,area_bn` columns.
- [ ] **[HUMAN]** Review the Bangla text before launch.

**Done when:** the full search, login and submission flow works in both languages.

## Phase 6. Real data

- [ ] **[HUMAN]** Choose the pilot thana and supply its real area list. The CSV in the starter is only a sample.
- [ ] Load the areas and starting categories: Plumber, Electrician, Gas cylinder, AC & fridge, Water filter, Cleaner. More may be added later, so categories come from the database, never hard-coded.
- [ ] Add an admin list filter for listings not checked in 6 months.
- [ ] **[HUMAN]** Collect, call and publish 50 to 100 providers.

Never create fake providers outside tests. The one exception is `demo_data`, which works only with `DEBUG=1`.

**Done when:** each category has several real choices in the pilot thana.

## Phase 7. Deployment

- [ ] **[HUMAN]** Buy a domain and open an SMS gateway account. Gateway approval may take a while, so start early.
- [ ] **[HUMAN]** Ask a lawyer about the Personal Data Protection Act 2026: consent before collection, retention, and whether data may be hosted abroad.
- [ ] **[HUMAN]** Rent an Ubuntu 24.04 server in an acceptable location.
- [ ] **[HUMAN]** Create Google login keys and an email account for sending codes. Test both for real.
- [ ] Accept only `013` to `019` numbers at login before sending real SMS.
- [ ] Match `send_sms` to the gateway's documentation. Treat an error reply as a failure, even with HTTP 200.
- [ ] Review `deploy/`: `env.example`, `nearby.service`, `Caddyfile`, `backup.sh` and `cron`. Create them if missing.
- [ ] Run `python manage.py check --deploy` and explain each remaining warning.
- [ ] Write `deploy/DEPLOY.md` with exact commands for first install, update, rollback and restore.
- [ ] **[HUMAN]** Run those commands on the server, with your help on any error.

Server requirements:

- Only SSH, 80 and 443 are open. PostgreSQL and Redis listen on localhost only.
- The app runs as its own user, on `127.0.0.1:8000` behind Caddy.
- Caddy overwrites `X-Real-IP` with the real visitor address.
- `DEBUG` is not set, and `.env` is readable only by the app user.
- Backups run nightly, are kept for 14 days, and are copied encrypted to a second machine.

**Done when:** the domain opens over HTTPS, a real code arrives by SMS, and one backup has been restored successfully.

## Phase 8. Launch check

- [ ] Final privacy policy, terms and consent wording are live.
- [ ] As a guest, search page source and network responses for a known number. It must not appear.
- [ ] Direct links to pending, suspended, rejected and removed listings return 404.
- [ ] Every flow works on a cheap Android phone over mobile data.
- [ ] Uptime monitoring and a low SMS balance alert are on.
- [ ] Invite a small group and record searches with no results, by area and category, without storing who searched.

**Done when:** every box is ticked. Do not launch with an open privacy item.

## Phase 9. Mobile app, later

Do not start this until I ask.

- [ ] Add Django REST Framework endpoints that call `directory/services.py`.
- [ ] Add token login with expiry and revocation.
- [ ] Repeat all privacy and limit tests against the API.
- [ ] Build the app in React Native.

## Not planned

Booking, payments, chat, ratings, provider accounts, photos and paid placement. Suggest them if useful, but do not build them.

## Prompt to start each session

> Read plan.md and CLAUDE.md. Do the next unfinished phase only. Show me which files you will change, build it, run the tests, tick the boxes, commit and stop.
