# Getting the three Google values

This guide produces the three settings the sync needs:

```
GOOGLE_CREDENTIALS_FILE=/etc/orgreg/google-credentials.json
GOOGLE_FORM_NEW_ID=
GOOGLE_FORM_KYC_ID=
```

Budget about 20 minutes. You need edit access to the Google Form, and
permission to create a project in Google Cloud.

> **Only one form exists today.** The "Register a new organization" form is
> live; the "Verify an existing organization" (KYC) form has not been built
> yet. You only need `GOOGLE_FORM_NEW_ID` — leave `GOOGLE_FORM_KYC_ID` empty
> in `.env` on purpose. `orgreg/settings.py` only adds a form to
> `GOOGLE_FORMS` when its ID is present, so an empty `GOOGLE_FORM_KYC_ID` is
> the normal, working state, not something left unfinished. Everywhere below
> that talks about "both forms" or the KYC form is instructions for **future
> work**, kept here so whoever builds that form later does not have to
> rediscover this process — skip those parts for now.

---

## Part 1 — The form ID

Open the form in the **editor** and read the ID out of the address bar:

```
https://docs.google.com/forms/d/1a2B3cD4eF5gH6iJ7kL8mN9oP0qR1sT2uV3wX4yZ/edit
                               └──────────────── this is the form ID ────┘
```

- `GOOGLE_FORM_NEW_ID` — the form for registering a **new organization**.
  This is the one you need today.
- `GOOGLE_FORM_KYC_ID` — **(future)** the form for **verifying an existing**
  organization, once it exists. Leave this blank until then.

### The mistake almost everyone makes

The link you send to applicants is **not** the form ID:

```
https://docs.google.com/forms/d/e/1FAIpQLSc.../viewform     ← WRONG, note the /d/e/
https://docs.google.com/forms/d/1a2B3cD.../edit             ← right
```

The `/d/e/1FAIpQLSc...` value is the *published* ID. The API does not accept it,
and you will get a `404` that looks like a permissions problem. If your ID starts
with `1FAIpQLS`, you copied the wrong one.

---

## Part 2 — The credentials file

The service authenticates as a **service account**: a robot Google account with
its own email address. You share the forms with that address, exactly as you
would with a colleague.

### Step 1 — Create a Google Cloud project

<https://console.cloud.google.com/projectcreate> — name it something like
`orgreg-sync`. If your organization already has a project for this kind of thing,
use that instead.

### Step 2 — Enable the two APIs

In **APIs & Services → Library**, find and enable both:

- **Google Forms API** (`forms.googleapis.com`) — reads the responses
- **Google Drive API** (`drive.googleapis.com`) — downloads the uploaded proof files

Both are required. Skipping Drive is a common cause of "rows appear but proof
files are missing".

**Check which project you are in.** If you reuse a project Google created for you
— anything named `gen-lang-client-…`, auto-created by AI Studio — neither API is
enabled in it, even though you have used that project for other things. Enabling
them in some *other* project of yours does nothing. The error you get names the
offending project number:

```
Google Forms API has not been used in project 97569645304 before or it is
disabled. Enable it by visiting https://console.developers.google.com/apis/api/
forms.googleapis.com/overview?project=97569645304 then retry.
```

Follow that exact link, and the matching one for `drive.googleapis.com`. Allow a
minute or two for the change to propagate before retrying.

### Step 3 — Create the service account

**IAM & Admin → Service Accounts → Create service account**.

- Name: `orgreg-sync`
- **Skip** the "Grant this service account access to the project" step. It needs
  no project roles at all — its access comes from the form being shared with it,
  not from IAM.

Copy its email address, which looks like:

```
orgreg-sync@orgreg-sync-123456.iam.gserviceaccount.com
```

You need it in Step 5. Call it **the robot address** below.

### Step 4 — Create the key file

On the service account: **Keys → Add key → Create new key → JSON**.

The browser downloads a `.json` file. That file *is* `GOOGLE_CREDENTIALS_FILE`.
Put it on the server and lock it down:

On a deployment host, where the app runs as its own service user:

```bash
sudo mkdir -p /etc/orgreg
sudo mv ~/Downloads/<downloaded>.json /etc/orgreg/google-credentials.json
sudo chown root:orgreg /etc/orgreg/google-credentials.json   # the service's group
sudo chmod 640 /etc/orgreg/google-credentials.json
```

That `orgreg` group is the Unix group your service runs as; it only exists if you
created it. On a laptop you have no such group — `chown` will say
`illegal group name` — and you do not need one. Just own it yourself and make it
private:

```bash
sudo mkdir -p /etc/orgreg
sudo mv ~/Downloads/<downloaded>.json /etc/orgreg/google-credentials.json
chmod 600 /etc/orgreg/google-credentials.json
```

**This file is a password.** Anyone holding it can read every response and every
identity document. Never commit it, never paste it into a ticket or a chat. If it
leaks, delete the key in the console — that revokes it immediately — and make a
new one.

### Step 5 — Share the form with the robot address

This is the step that actually grants access, and the one people forget.

In the form's editor: **⋮ (top right) → Add collaborators**, paste the robot
address, and give it **Editor**. Do this for the new-organization form. **(Future:**
when the KYC form exists, repeat this step for it too, and set
`GOOGLE_FORM_KYC_ID`.**)**

Editor is not optional. The Forms API has no read-only collaborator level, so
`forms.responses.list` returns `403` for anything less. The service only ever
issues read calls — its OAuth scopes are `forms.responses.readonly` and
`drive.readonly`, so it cannot modify your forms even though the sharing level
would permit it.

### Step 6 — Share the file-upload folder

A file-upload question does not put the file in the response. Google stores it in
**the form owner's Drive**, in a folder named:

```
<Form name> (File responses)
```

Find that folder in the owner's Drive, then **Share → paste the robot address →
Viewer**. **(Future:** do this for the KYC form's folder too, once it exists and
collects uploads.**)**

Miss this step and the sync still works — it is built for exactly this case. Rows
import normally, but each proof file is stored as a Drive link with an error
instead of a downloaded copy, and the review page shows the link in red. After
fixing the sharing, run:

```bash
manage.py sync_responses --retry-files
```

and the files are fetched without re-importing anything.

---

## Part 3 — Check it works

Fill in your `.env`, then:

```bash
set -a && . ./.env && set +a
.venv/bin/python manage.py shell -c "
from django.conf import settings
from registration.google import build_client
client = build_client()
for form_id in settings.GOOGLE_FORMS:
    n = len(list(client.list_responses(form_id, None)))
    print(form_id, '->', n, 'responses readable')
"
```

Today, with only `GOOGLE_FORM_NEW_ID` set, this prints **one line** with a
count (`0` is fine — it means access works and nobody has applied yet). Once
`GOOGLE_FORM_KYC_ID` is also set (future work), the same loop naturally prints
a second line — no code change needed, since it iterates `settings.GOOGLE_FORMS`.
Then do a real run:

```bash
.venv/bin/python manage.py sync_responses --full
```

Expected: one summary line per form, e.g. `form-id: 3 created, 0 updated, 0
skipped, 0 failed`. Open `/admin/` and the rows are in the queue.

---

## Troubleshooting

| What you see | What it means |
|---|---|
| `404` on a form | Wrong ID — you probably used the `/d/e/1FAIpQLS.../viewform` value. See Part 1. |
| `403 PERMISSION_DENIED` on a form | Step 5 missed, or shared with the wrong address. Re-check the robot address character for character. |
| `403 SERVICE_DISABLED` | Step 2 missed. The message names which API to enable. |
| Rows import, proof files all show a red Drive link | Step 6 missed. Fix the sharing, then `sync_responses --retry-files`. |
| Every field empty but rows appear | Access is fine; the question-ID map is not filled in. See `docs/operations.md`. |
| `RuntimeError: GOOGLE_CREDENTIALS_FILE is not set` | The env var did not reach the process. Cron does not read your shell profile — set it in the crontab or a systemd unit. |
| `429` or `503` | Rate limiting or a Google outage. The sync retries with backoff and holds its watermark, so the next run picks up. No action needed. |

---

## If your Workspace blocks sharing with the robot address

Some Workspace domains forbid sharing files outside the organization, which stops
Step 5. Two alternatives exist, and **both need a code change** — the current
`build_client()` in `registration/google.py` only loads a service account key:

**Domain-wide delegation.** A Workspace admin authorises the service account's
client ID for the two scopes under *Admin console → Security → Access and data
control → API controls → Domain-wide delegation*. The service account then
impersonates a real user who owns the forms, so no sharing is needed. Code change:
`build_client()` must call `.with_subject('owner@yourdomain.com')` on the
credentials.

**OAuth as the form owner.** A one-time browser consent as the owner, storing the
resulting refresh token. Code change: `build_client()` must load the token with
`google.oauth2.credentials.Credentials.from_authorized_user_file` instead of
`service_account.Credentials.from_service_account_file`, and choose between the
two based on the file's contents.

Try Step 5 first. It needs no code change and no admin involvement.

> **Correction to the design spec.** Section 10 of
> `docs/superpowers/specs/2026-09-21-org-registration-service-design.md` states
> that the Forms API "does not accept a bare service account" and presents
> delegation and OAuth as the only two options. That is wrong: a service account
> that has been shared onto the form is an ordinary collaborator and works fine,
> which is why it is the path documented here — and the only one the shipped code
> supports today.
