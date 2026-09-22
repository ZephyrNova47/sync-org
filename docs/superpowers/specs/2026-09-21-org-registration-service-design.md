# Organization Registration Review Service — Design

Date: 2026-09-21
Status: approved, ready for implementation planning

## 1. Context

The VNOI online judge (`OJ`, a DMOJ fork) grew an organization registration
feature on branch `organization-registration-form`, commit `b18bafe5d`: a model,
two public forms, file uploads, Django admin review actions, templates and tests
— about 1,380 lines across 20 files.

That feature is being pulled out of the judge. Intake moves to Google Forms, and
this new service exists only so staff can review what arrives. The judge and this
service share no database, no code and no runtime connection.

## 2. Goal

A small Django application that mirrors responses from two Google Forms into a
local SQLite table and gives reviewers an interface to approve or reject them.

Approval is a state change and nothing more. Creating the approved organization
in the judge is a manual step someone performs afterwards, by hand, in the
judge's own admin.

## 3. Scope

### In scope

- Polling two Google Forms for new responses and mirroring them locally.
- Downloading each response's uploaded proof files into local storage.
- A Django admin review queue: browse, filter, search, open, approve, reject
  with a note.
- Two staff roles: one seeded super administrator, and reviewer accounts the
  super administrator creates.
- Serving proof files to signed-in staff only.

### Out of scope

- Any public-facing form. Google Forms owns intake entirely.
- Any account for applicants. They never sign in here.
- Any connection to the judge: no shared database, no API calls in either
  direction, no foreign keys, no single sign-on.
- Creating organizations in the judge on approval.
- Notifying applicants of a decision. Handled out of band.

## 4. Decisions

These were settled during design. They are recorded here with their reasoning so
implementation does not relitigate them.

| Decision | Choice | Why |
|---|---|---|
| Stack | Django + SQLite | The review interface is the whole product, and Django admin supplies it — along with staff login, groups, permissions and user management — at no cost. Every alternative means hand-building all of it. |
| Coupling to the judge | None | The service cannot see judge data, so no validation rule that queries the judge can survive. Reviewers apply that judgement instead. |
| Ingestion | Google Forms API, polled | The service pulls, so it needs no publicly reachable endpoint. `forms.responses.list` supplies a stable `responseId`, which makes deduplication exact. |
| Proof files | Downloaded into the service | Google keeps uploads in the form owner's Drive. Downloading means reviewers need no Drive access and the files outlive any tidy-up of that folder. The Drive scope is a marginal addition to credentials already required. |
| Form layout | Two separate forms | One for registering a new organization, one for verifying an existing one. The form a response came from determines its `kind`. |
| Super administrator | Seeded from environment | Created by an idempotent management command so nobody sets it up by hand. The password comes from an environment variable rather than source, so it is not committed to the repository. |
| Reviewer accounts | Unlimited, created by the super administrator | A hard cap is extra code and becomes an obstacle the day a reviewer leaves. |

## 5. Architecture

```
  Google Form (new org) ─┐
                         ├─> Forms API ─> sync_responses ─> SQLite
  Google Form (KYC) ─────┘   Drive API ─> MEDIA_ROOT/proof/
                                               │
                                               v
                             Django admin  ──  reviewer approves / rejects
                                               │
                                               v
                             (manual) operator creates the org in the judge
```

Two moving parts: a management command run from cron, and the admin site. There
is no web API, no background worker and no message queue.

## 6. Data model

### `Registration`

Google Forms is the source of truth for what an applicant said. This table is a
local mirror of that, plus the review state that only exists here.

```python
class Registration(models.Model):
    class Kind(models.TextChoices):
        NEW = 'new', _('Register a new organization')
        KYC = 'kyc', _('Verify an existing organization')

    class State(models.TextChoices):
        PENDING  = 'pending',  _('Pending')
        APPROVED = 'approved', _('Approved')
        REJECTED = 'rejected', _('Rejected')

    # provenance
    form_id      = models.CharField(max_length=64)
    response_id  = models.CharField(max_length=128, unique=True)
    submitted_at = models.DateTimeField()
    raw_response = models.JSONField()

    kind  = models.CharField(max_length=3, choices=Kind.choices)
    state = models.CharField(max_length=8, choices=State.choices,
                             default=State.PENDING, db_index=True)

    # mapped from the response — every one of these is blank=True
    name              = models.CharField(max_length=128, blank=True)
    slug              = models.CharField(max_length=128, blank=True)
    short_name        = models.CharField(max_length=20,  blank=True)
    about             = models.TextField(blank=True)
    reason            = models.TextField(blank=True)
    organization_name = models.CharField(max_length=128, blank=True)
    applicant_name    = models.CharField(max_length=128, blank=True)
    facebook          = models.CharField(max_length=256, blank=True)
    email             = models.EmailField(blank=True)
    phone             = models.CharField(max_length=32,  blank=True)
    proof_files       = models.JSONField(default=list)

    # review
    reviewer    = models.ForeignKey(settings.AUTH_USER_MODEL, null=True,
                                    blank=True, on_delete=models.SET_NULL)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True)

    class Meta:
        ordering = ('-submitted_at',)
```

Three properties of this model are deliberate and load-bearing:

**`response_id` is unique.** This is what makes the sync idempotent. Running the
command twice, or with an overlapping time window, or concurrently, cannot
produce a duplicate row.

**Every mapped field is `blank=True` and nothing is validated on import.** All
the validation the judge's version performed — required fields per kind, slug
collision against existing organizations, the per-user organization limit, the
"one pending request per user" rule, checking that a KYC applicant really
administers the organization they name — queried judge tables that this service
cannot see. Rejecting a response at import time would silently discard a real
submission that a human could have acted on. Judgement belongs to the reviewer.

**`raw_response` holds the entire payload.** The field map is keyed by opaque
Google question IDs and will drift when someone edits a form. Keeping the raw
answer means a wrong or incomplete mapping is always recoverable by backfill,
never a data loss.

### `SyncCursor`

```python
class SyncCursor(models.Model):
    form_id        = models.CharField(max_length=64, primary_key=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    last_run_at    = models.DateTimeField(null=True, blank=True)
    last_error     = models.TextField(blank=True)
```

One row per configured form. `last_synced_at` is a watermark used to keep each
poll small; it is an optimisation, not the correctness mechanism. Correctness
rests on `response_id` being unique.

## 7. Ingestion

```
manage.py sync_responses [--form ID] [--since ISO8601] [--full] [--retry-files]
```

For each form in `settings.GOOGLE_FORMS`:

1. Read its `SyncCursor`. Query from `last_synced_at` minus a five minute
   overlap, to tolerate clock skew and responses landing out of order. Re-seeing
   a response is harmless.
2. Page through `forms.responses.list(formId, filter='timestamp > "<since>"')`.
3. For each response, in its own transaction:
   - Map answers to fields using that form's configured map.
   - `get_or_create(response_id=...)`.
   - If the row already existed **and is still `PENDING`**, update it: the
     respondent edited their answer. If it has already been reviewed, leave it
     untouched and log a warning — a decision is not silently invalidated.
   - Download any proof files not already stored.
4. Advance `last_synced_at` to the greatest `lastSubmittedTime` seen.

Run from cron every five minutes, under `flock`, so two runs cannot overlap.
Overlap would be safe but would make the logs hard to read.

### Field mapping

`forms.responses.list` returns answers keyed by opaque question IDs such as
`2f8c1a3b`, not by question text. The mapping lives in configuration:

```python
# registration/forms_map.py — committed
NEW_ORG_MAP = {'2f8c1a3b': 'applicant_name', '7de4f012': 'email', ...}
KYC_MAP     = {...}

# orgreg/settings.py — assembled from the environment plus the committed maps
GOOGLE_FORMS = {
    env('GOOGLE_FORM_NEW_ID'): {'kind': 'new', 'map': NEW_ORG_MAP},
    env('GOOGLE_FORM_KYC_ID'): {'kind': 'kyc', 'map': KYC_MAP},
}
```

The split is deliberate: question IDs are not secret and belong in version
control, where a change to them is reviewable. Form IDs identify which
environment's forms to read, so they come from the environment and a staging
deployment can point at test forms without a code change.

A question ID with no mapping is logged as a warning and left in
`raw_response`; it never fails an import.

### Proof files

A file upload question returns Drive file IDs, not bytes. For each one the sync
calls `drive.files.get(fileId, alt='media')` and writes the content to
`MEDIA_ROOT/proof/<uuid><ext>`, recording the relative path in `proof_files`.

If a download fails, the row is still created. The Drive URL is stored in
`proof_files` as a fallback entry so the reviewer has something to follow, and
`--retry-files` re-attempts the download later. Losing the whole submission
because one file could not be fetched would be the worse failure.

### Failure handling

| Failure | Behaviour |
|---|---|
| One response raises | Log it, continue the batch, exit non-zero so cron surfaces it |
| Google returns 429 or 5xx | Retry with backoff; on exhaustion leave the cursor unadvanced so the next run retries |
| Unknown question ID | Warn, import everything else, keep the answer in `raw_response` |
| Drive download fails | Create the row anyway, store the Drive URL, flag for `--retry-files` |
| Respondent edits a reviewed response | Do not overwrite; log a warning for the reviewer |
| Two runs overlap | Prevented by `flock`; would be safe regardless |

## 8. Roles and authentication

| Role | How it exists | Permissions |
|---|---|---|
| Applicant | Not a user of this service | None. Interacts only with Google Forms. |
| Reviewer | Django staff user in the `Reviewers` group | `view` and `change` on `Registration`. Nothing else. |
| Super administrator | Django superuser, seeded from the environment | Everything, plus creating and disabling reviewer accounts. |

**Seeding.** `manage.py create_admin` is idempotent and runs after `migrate`.
It reads `SUPERADMIN_USERNAME`, `SUPERADMIN_EMAIL` and `SUPERADMIN_PASSWORD` from
settings, which read the environment. If the account is absent it is created; if
present, the command ensures `is_staff` and `is_superuser` and leaves the
existing password alone, so a redeploy never resets a rotated password.

**Reviewer accounts.** A `Reviewer` proxy model of `auth.User` is registered in
the admin, visible only to superusers. Saving one sets `is_staff` and adds the
`Reviewers` group, so creating a reviewer is a username and a password and
nothing else. The group and its two permissions are created by a data migration.

Reviewers hold no `auth.User` permissions, so a reviewer cannot create another
reviewer. Only the super administrator can.

## 9. Review interface

`RegistrationAdmin` is the product.

- **List.** Submitted time, kind, applicant name, organization (`name` or
  `organization_name`), email, state, reviewer. Filters on state, kind and
  submitted time; `date_hierarchy` on `submitted_at`; search across applicant
  name, email, organization name and slug; newest first.
- **Detail.** Every field sourced from Google is read-only — a reviewer records
  a decision, they do not edit what somebody submitted. `review_note` is the
  only writable field. Proof files render as links to the protected view.
- **Actions.** Approve is a bulk action. Reject uses Django's intermediate
  confirmation page so the note is mandatory rather than optional. Both set
  `reviewer` and `reviewed_at`, and both refuse to act on a row that is not
  `PENDING`.
- **Add is disabled** — rows come from Google alone. **Delete is disabled for
  reviewers** and left to the super administrator.

### Serving proof files

`GET /proof/<registration_pk>/<index>` is wrapped in `staff_member_required` and
streams the file with `FileResponse`. `MEDIA_ROOT` sits outside any directory the
web server serves directly, so a proof file is unreachable without a staff
session.

These uploads are identity documents. A UUID filename is obscurity, not access
control, which is why the download path is authenticated rather than merely
unguessable.

## 10. Configuration

Environment:

```
DJANGO_SECRET_KEY
DJANGO_DEBUG                 default false
DJANGO_ALLOWED_HOSTS
SUPERADMIN_USERNAME          default 'admin'
SUPERADMIN_EMAIL
SUPERADMIN_PASSWORD          required; no default
GOOGLE_CREDENTIALS_FILE      path to the service account or OAuth token file
GOOGLE_FORM_NEW_ID
GOOGLE_FORM_KYC_ID
MEDIA_ROOT                   default ./media
```

Committed to the repository: the field maps, and `.env.example` documenting every
variable above.

### Google credentials

> **Corrected 2026-09-22 — this section was wrong as written.** It claimed the
> Forms API "does not accept a bare service account" and named delegation and
> OAuth as the only two options. In fact a service account that has been shared
> onto the form is an ordinary collaborator and works normally. That is the
> simplest path, it needs no Workspace administrator, and it is the only one the
> shipped `build_client()` supports. Step-by-step instructions are in
> `docs/google-setup.md`; the original text is kept below for the record.

**What the service actually does:** authenticate as a service account whose key
file is `GOOGLE_CREDENTIALS_FILE`, with both Google Forms shared to that service
account's email as Editor (the Forms API has no read-only collaborator level) and
the `(File responses)` Drive folder shared to it as Viewer. The service account
needs no IAM project roles. Its scopes stay read-only.

The two paths below remain valid fallbacks for a Workspace that forbids sharing
outside the organisation, but **each requires a change to `build_client()`**,
which today only calls `service_account.Credentials.from_service_account_file`:

1. **Domain-wide delegation** in the Workspace organisation. A Workspace
   administrator authorises the service account's client ID for
   `forms.responses.readonly` and `drive.readonly`. Requires
   `.with_subject(<form owner>)` on the credentials.
2. **One-time OAuth consent** as the form owner, storing the resulting refresh
   token in the file at `GOOGLE_CREDENTIALS_FILE`. Requires loading it with
   `google.oauth2.credentials.Credentials.from_authorized_user_file`.

If none of the three is available, the fallback is to poll the linked Google
Sheet instead, which only requires sharing the sheet with a service account — at
the cost of losing the stable `responseId`, so deduplication would key on
timestamp and email instead.

## 11. Testing

No test touches Google. A fake client replays captured `forms.responses.list`
payloads held as fixtures.

Sync:

- A fresh import creates the expected rows with the expected field values.
- Running the sync twice imports nothing the second time.
- An edited response updates a pending row.
- An edited response does **not** modify a row that has been approved or
  rejected.
- An unknown question ID is tolerated, logged, and does not fail the import.
- A failed Drive download still produces a row, with the Drive URL recorded.
- A malformed response does not abort the rest of the batch, and the command
  exits non-zero.
- The watermark advances to the newest response seen.

Admin and permissions:

- A reviewer can approve and reject.
- A reviewer cannot add or delete a registration.
- A reviewer cannot reach the Reviewers page; a super administrator can.
- Approve and reject refuse a row that is not pending.
- An anonymous request for a proof file is refused.
- A signed-in non-staff request for a proof file is refused.

`create_admin`:

- Creates the account when absent.
- Is idempotent, and does not reset an existing password.

## 12. Repository layout

```
vnoj-org-registration/
  manage.py
  requirements.txt            django, google-api-python-client, google-auth
  .env.example
  README.md
  docs/superpowers/specs/
  orgreg/                     project
    settings.py  urls.py  wsgi.py
  registration/               the app
    models.py                 Registration, SyncCursor
    admin.py                  RegistrationAdmin, ReviewerAdmin
    views.py                  protected proof file download
    google.py                 Forms and Drive clients
    sync.py                   mapping and import
    forms_map.py              question ID to field, per form
    management/commands/
      sync_responses.py
      create_admin.py
    migrations/
      0001_initial.py
      0002_reviewers_group.py
    tests/
```

SQLite at `db.sqlite3`. No Celery, no Django REST Framework, no message broker.

## 13. Deployment

```
pip install -r requirements.txt
python manage.py migrate
python manage.py create_admin
```

Cron:

```
*/5 * * * * flock -n /tmp/orgreg-sync.lock \
    /path/to/venv/bin/python /path/to/manage.py sync_responses >> /var/log/orgreg-sync.log 2>&1
```

## 14. Risks

**Field map drift.** Editing a Google Form question can change or add question
IDs, and a mapped field would quietly stop being populated. Mitigated by warning
on unknown IDs and keeping `raw_response`, so any drift is repairable by
backfill rather than being data loss. Anyone editing the forms needs to know
this.

**Google credentials.** See section 10. This is the one item that could block
implementation and should be confirmed first.

**Manual step after approval.** An approved registration still has to be created
in the judge by hand. Nothing here prevents that being forgotten. If it becomes a
problem, the smallest fix is an export command listing approved registrations not
yet marked as done, which would need one extra boolean field.

## 15. Follow-up outside this service

The judge's branch `organization-registration-form` carries commit `b18bafe5d`,
which is unmerged. Since intake now belongs to Google Forms, the assumption is
that the branch is abandoned rather than merged. If any part of it has already
reached `master`, it needs reverting there. This is judge-side work and is not
part of this service.
