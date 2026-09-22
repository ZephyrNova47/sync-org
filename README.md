# Organization registration review service

Applicants fill in a Google Form. This service mirrors those responses into a
local database every five minutes and gives staff a queue to approve or reject
them. Opening the queue also pulls new responses itself, at most once every
`ADMIN_AUTOSYNC_SECONDS` (default 60s), so a submission shows up without
waiting for cron — useful on a laptop, where there is no cron at all. A
**Sync now** button on the queue forces a pull regardless of the throttle.
Cron remains the mechanism that keeps the queue current when nobody has it
open.

It has no connection to the VNOI judge: no shared database, no API calls, no
single sign-on. Approving a registration here records a decision. Creating the
organization in the judge is a separate manual step.

Design: `docs/superpowers/specs/2026-09-21-org-registration-service-design.md`
Google setup (start here): `docs/google-setup.md`
Operations: `docs/operations.md`

## Running it locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env          # then fill it in — see docs/google-setup.md
set -a && . ./.env && set +a
.venv/bin/python manage.py migrate
.venv/bin/python manage.py create_admin
.venv/bin/python manage.py runserver
```

The admin is at http://localhost:8000/admin/.

`SUPERADMIN_PASSWORD` must be set in `.env` before `create_admin` will create
the account — it refuses to run without one. `create_admin` is safe to run
again on every deploy: it never touches a password that has already been set.

`.env.example` ships with production-shaped placeholders
(`DJANGO_ALLOWED_HOSTS=orgreg.example.com`, `DJANGO_DEBUG=false`). Running
locally against `localhost`/`127.0.0.1` with those as shipped returns
`400 Bad Request` — Django rejects any `Host` header not in `ALLOWED_HOSTS`
once `DEBUG` is off. For local work, also set in `.env`:

```
DJANGO_DEBUG=true
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
```

(`GOOGLE_CREDENTIALS_FILE` and `MEDIA_ROOT` can stay at their placeholder
paths for `migrate`/`create_admin`/`runserver` — nothing reads them until you
run the sync.)

## Tests

```bash
.venv/bin/pytest
```

No test touches the network or needs a Google credential.

## Who can do what

| Role | How it is created | What it can do |
|---|---|---|
| Applicant | Not a user here | Fills in the Google Form |
| Reviewer | Super administrator adds one under Admin → Reviewers | Approve and reject registrations |
| Super administrator | `manage.py create_admin`, from the environment | Everything, plus creating reviewers |

## Before it will sync anything

`registration/forms_map.py` maps each Google Form question ID to a
`Registration` field. The "Register" (new organization) form's map is already
filled in and verified against the live form. The "Verify an existing
organization" form does not exist yet, so its map (`KYC_MAP`) is still empty —
every response that arrives is treated as `kind=new` until that form is built
and mapped. `docs/operations.md` explains how to read question IDs out of a
form and re-check the map after someone edits a question.

## What gets stored

Each `Registration` row mirrors one Google Form response plus its review
state: applicant and organization details (`applicant_name`, `vnoj_username`,
`workplace`, `organization_type`, `codeforces`, `facebook`, `email`, `about`,
`reason`, `commitment`), any uploaded proof files, and — filled in by the
reviewer, not the applicant — `name`, which records which organization was
actually created in the judge after approval.

`MEDIA_ROOT` holds the identity documents applicants upload as proof. It must
sit outside any directory the web server serves; see `docs/operations.md`.
