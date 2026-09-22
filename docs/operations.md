# Operations

## Google credentials

**Getting them from scratch: see `docs/google-setup.md`** — that guide walks
through creating the service account, sharing the registration form and its
Drive upload folder with it, and reading the form ID out of the editor URL
(it also covers the second, KYC form, clearly marked as future work — that
form does not exist yet). Read it first; this section covers what happens
after you have `GOOGLE_CREDENTIALS_FILE` and `GOOGLE_FORM_NEW_ID`
(`GOOGLE_FORM_KYC_ID` stays empty until the KYC form exists).

## The question maps

`registration/forms_map.py` holds one dict per form — `NEW_ORG_MAP` and
`KYC_MAP` — mapping each Google Form question ID to the `Registration` field
it fills.

**`NEW_ORG_MAP` is already filled in.** It holds all eleven question IDs for
the live "Register" form, read from the API and verified against it. You do
not need to fill it in again — you need to *re-check* it whenever somebody
edits a question in that form, because adding, removing or replacing a
question can silently change its ID.

**`KYC_MAP` is still empty** — an empty dict in the file, not commented out.
The "Verify an existing organization" form does not exist yet. Until it is built and its
questions mapped, every response the sync reads is treated as `kind=new`
(`GOOGLE_FORM_KYC_ID` is simply left unset — see `orgreg/settings.py`, which
only adds a form to `GOOGLE_FORMS` when its ID is present).

### Re-reading question IDs

Question IDs are opaque and are not visible in the Google Forms editor. The
service account credential already in `GOOGLE_CREDENTIALS_FILE` can read the
form definition itself — no separate human login or gcloud token is needed:

```bash
set -a && . ./.env && set +a
.venv/bin/python manage.py shell -c "
from django.conf import settings
from registration.google import build_client
c = build_client()
for form_id in settings.GOOGLE_FORMS:
    form = c.get_form(form_id)
    for item in form.get('items', []):
        q = (item.get('questionItem') or {}).get('question') or {}
        if q.get('questionId'):
            print(q['questionId'], '-', item.get('title'))
"
```

Match each printed title against the matching `Registration` field name, and
commit any change to `registration/forms_map.py` — the IDs are not secret, so
a change to them is reviewable in the normal way.

A question ID that is not in the map is logged as a warning on every sync and
its answer is kept in `Registration.raw_response`, so nothing is lost — but the
field will read as empty in the review queue until the map is fixed. After
fixing it, re-import with `manage.py sync_responses --full`, which is safe:
response IDs are unique, so no row is duplicated, and pending rows are updated
in place.

**Anyone editing a Google Form must know this.** Adding, removing or replacing a
question can change its ID, and the mapped field will quietly stop filling in.

## Running the sync

```bash
manage.py sync_responses                 # normal: from the watermark
manage.py sync_responses --full          # re-read everything; safe, idempotent
manage.py sync_responses --form <id>     # one form only
manage.py sync_responses --since 2026-09-01T00:00:00Z
manage.py sync_responses --retry-files   # re-attempt failed Drive downloads
```

The command exits non-zero if any response failed, so cron will report it. Rows
that imported successfully are already saved; a non-zero exit never means
nothing was written.

Cron:

```
*/5 * * * * flock -n /tmp/orgreg-sync.lock \
    /srv/orgreg/.venv/bin/python /srv/orgreg/manage.py sync_responses \
    >> /var/log/orgreg-sync.log 2>&1
```

`flock` is for legible logs rather than safety — overlapping runs are harmless,
because `Registration.response_id` is unique.

## Opening the review queue also syncs

Cron alone leaves a gap of up to five minutes, and on a laptop there is no
cron at all. So opening Admin → Registrations pulls new responses itself, at
most once every `ADMIN_AUTOSYNC_SECONDS` seconds (default 60; set to `0` to
disable and rely on cron only). The throttle uses `SyncCursor.last_run_at`,
which every sync writes — including a manual `manage.py sync_responses` — so
a recent run of any kind suppresses the next auto-pull. Filtering, searching
and paging all re-render the changelist as a `GET`, so they are throttled the
same way; submitting an approve/reject action is a `POST` and never triggers
a pull, so a reviewer's decision is never delayed by Google.

The **Sync now** button on the queue calls `/admin/registration/registration/
sync-now/`, which ignores the throttle and pulls immediately. It requires
change permission on registrations, same as the approve/reject actions.

Either path is wrapped so a Google failure — unreachable network, bad
credentials, API error — becomes an admin warning message, never a broken
page: reviewers keep working on what already arrived. Cron remains the
mechanism that keeps the queue current when nobody has it open.

## Checking that the sync is healthy

Admin → Sync cursors, visible to the super administrator. Each form shows when
it last synced, when it last ran, and whether it errored. A `last_run_at` that
has stopped advancing means cron is not running; a populated `last_error` means
Google or the mapping is at fault, and the log has the detail.

## Deploying

```bash
pip install -r requirements.txt
manage.py migrate
manage.py create_admin
manage.py collectstatic --noinput
```

`create_admin` is safe on every deploy. It never resets a password that
has been rotated by hand; it only creates the account when it is missing, and
restores the staff and superuser flags if something removed them.

`MEDIA_ROOT` holds identity documents. It must sit outside any directory the web
server serves, and it should be backed up and access-audited like the sensitive
data it is.

### Proof files are never deleted automatically

No code path removes a file from `MEDIA_ROOT`. They accumulate in at least
three ways:

- A `create` that fails after the file's bytes were already written to disk.
- A pending respondent replacing an uploaded document — the superseded file
  is left in place, not removed.
- A superuser deleting a `Registration` row from the admin — the row goes,
  the files it referenced under `MEDIA_ROOT` do not.

This is a policy decision for whoever owns the data, not something this
service does on its own. If a retention policy for identity documents is
needed, a separate cleanup process has to be built for it.

## `manage.py check --deploy`

Run before every deploy. In development, with `DJANGO_DEBUG` unset or false
and no HTTPS in front of the dev server, it reports warnings that are expected
and not bugs: `security.W004`/`W008`/`W012`/`W016` (HSTS, SSL redirect, secure
cookies — all meaningless without HTTPS in front of the app) and `security.W009`
(the default `DJANGO_SECRET_KEY` is a development placeholder) and
`security.W020` (`DJANGO_ALLOWED_HOSTS` empty). In production, set
`DJANGO_SECRET_KEY` to a long random value, set `DJANGO_ALLOWED_HOSTS`, and put
a TLS-terminating reverse proxy in front of the app; a reverse proxy that
handles HTTPS itself can be configured to set the `SECURE_*` cookie flags and
HSTS at that layer instead of in Django.

## Troubleshooting

**A proof file downloads instead of previewing in the browser.** This is by
design, not a bug. The form accepts any file type, so `registration/views.py`
only renders `.jpg`, `.jpeg`, `.png`, `.webp` and `.pdf` inline; every other
extension is served as `application/octet-stream` with a `Content-Disposition:
attachment`. An applicant could otherwise upload an `.html` or `.svg` file
that would execute in the reviewer's own authenticated admin session if it
were rendered inline. There is nothing to fix — the file is still reachable,
it just downloads instead of previewing.
