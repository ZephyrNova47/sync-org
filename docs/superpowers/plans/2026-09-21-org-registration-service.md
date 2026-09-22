# Organization Registration Review Service Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a standalone Django service that mirrors responses from two Google Forms into SQLite and gives staff a review queue to approve or reject them.

**Architecture:** A cron-driven management command polls the Google Forms API, maps opaque question IDs to model fields, downloads proof uploads from Drive, and writes rows keyed by Google's `responseId` so re-runs are idempotent. Django admin is the entire user interface: a seeded super administrator creates reviewer accounts, and reviewers approve or reject pending rows. Nothing connects to the VNOI judge.

**Tech Stack:** Python 3.12, Django 4.2 LTS, SQLite, `google-api-python-client`, `google-auth`, pytest + pytest-django.

**Spec:** `docs/superpowers/specs/2026-09-21-org-registration-service-design.md`

## Global Constraints

- Python 3.12; Django 4.2 LTS, matching the VNOI judge so the two stay on one Django version. Runtime dependencies are exactly: `Django`, `google-api-python-client`, `google-auth`. Dev-only: `pytest`, `pytest-django`.
- No Celery, no Django REST Framework, no message broker, no HTTP API.
- No import of, reference to, or network call to the VNOI judge. This service shares no database and no code with it.
- Every field sourced from a Google Form is `blank=True` and is **never** validated on import. Rejecting a response at import time would discard a real submission.
- `Registration.response_id` is `unique=True`. This is the sole correctness mechanism for deduplication; the sync watermark is only an optimisation.
- Proof uploads are identity documents. They are served only through an authenticated staff view, never by the web server directly. `MEDIA_ROOT` must sit outside any statically served directory.
- Secrets come from environment variables. No password, key or token is committed.
- Every task ends with a commit.

## Proof file entry shape

`Registration.proof_files` is a JSON list. The spec calls for a Drive URL fallback when a download fails; this plan fixes the exact shape both cases use, because several tasks depend on it:

```python
# Downloaded successfully:
{"file_id": "1AbC...", "name": "cccd.jpg", "path": "proof/3f2a....jpg"}

# Download failed — reviewer follows the link, --retry-files retries it:
{"file_id": "1AbC...", "name": "cccd.jpg",
 "url": "https://drive.google.com/file/d/1AbC.../view", "error": "HttpError 403"}
```

An entry has `path` if and only if the bytes are stored locally. `--retry-files` selects entries with no `path`.

---

### Task 1: Project scaffold

**Files:**
- Create: `requirements.txt`, `requirements-dev.txt`, `pytest.ini`, `.env.example`
- Create: `manage.py`, `orgreg/__init__.py`, `orgreg/settings.py`, `orgreg/urls.py`, `orgreg/wsgi.py`
- Create: `registration/__init__.py`, `registration/apps.py`, `registration/models.py`, `registration/admin.py`, `registration/tests/__init__.py`
- Test: `registration/tests/test_settings.py`

**Interfaces:**
- Consumes: nothing.
- Produces: an importable Django project `orgreg` with app `registration` installed; `orgreg.settings` exposing `GOOGLE_FORMS: dict`, `PROOF_DIR: str`, `SYNC_OVERLAP: datetime.timedelta`, `SUPERADMIN_USERNAME/EMAIL/PASSWORD: str`.

- [ ] **Step 1: Create the dependency files**

`requirements.txt`:

```
Django==4.2.*
google-api-python-client==2.*
google-auth==2.*
```

`requirements-dev.txt`:

```
-r requirements.txt
pytest==8.*
pytest-django==4.*
```

- [ ] **Step 2: Install dependencies**

Run:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

Expected: installs without error.

- [ ] **Step 3: Write the failing test**

Create `registration/tests/__init__.py` (empty) and `registration/tests/test_settings.py`:

```python
import datetime

from django.conf import settings


def test_registration_app_is_installed():
    assert 'registration' in settings.INSTALLED_APPS


def test_sync_settings_have_expected_types():
    assert isinstance(settings.GOOGLE_FORMS, dict)
    assert isinstance(settings.SYNC_OVERLAP, datetime.timedelta)
    assert settings.PROOF_DIR == 'proof'


def test_media_root_is_not_served_statically():
    # Proof uploads are identity documents: no URL may map to them.
    assert settings.MEDIA_URL is None
    assert not str(settings.MEDIA_ROOT).startswith(str(settings.STATIC_ROOT))
```

- [ ] **Step 4: Run test to verify it fails**

Run: `.venv/bin/pytest -q`
Expected: FAIL — pytest cannot configure Django settings, or `orgreg` is not importable.

- [ ] **Step 5: Create `manage.py`**

```python
#!/usr/bin/env python
import os
import sys

if __name__ == '__main__':
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'orgreg.settings')
    from django.core.management import execute_from_command_line
    execute_from_command_line(sys.argv)
```

Make it executable: `chmod +x manage.py`

- [ ] **Step 6: Create the project package**

`orgreg/__init__.py` — empty.

`orgreg/settings.py`:

```python
import datetime
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None):
    value = os.environ.get(name, default)
    if value is None:
        raise RuntimeError('Missing required environment variable: %s' % name)
    return value


SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'insecure-development-key')
DEBUG = os.environ.get('DJANGO_DEBUG', 'false').lower() == 'true'
ALLOWED_HOSTS = [h for h in os.environ.get('DJANGO_ALLOWED_HOSTS', '').split(',') if h]

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'registration',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'orgreg.urls'
WSGI_APPLICATION = 'orgreg.wsgi.application'

TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [BASE_DIR / 'templates'],
    'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request',
        'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
    ]},
}]

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    },
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Ho_Chi_Minh'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Proof uploads are identity documents. MEDIA_ROOT is deliberately NOT served
# by the web server; the only way to read a file is the staff-only view.
MEDIA_ROOT = Path(os.environ.get('MEDIA_ROOT', BASE_DIR / 'media'))
MEDIA_URL = None
PROOF_DIR = 'proof'

# Super administrator, seeded by `manage.py create_admin`.
SUPERADMIN_USERNAME = os.environ.get('SUPERADMIN_USERNAME', 'admin')
SUPERADMIN_EMAIL = os.environ.get('SUPERADMIN_EMAIL', 'admin@example.com')
SUPERADMIN_PASSWORD = os.environ.get('SUPERADMIN_PASSWORD', '')

# How far before the watermark each poll re-reads, to tolerate clock skew and
# out-of-order arrival. Re-seeing a response is harmless: response_id is unique.
SYNC_OVERLAP = datetime.timedelta(minutes=5)

GOOGLE_CREDENTIALS_FILE = os.environ.get('GOOGLE_CREDENTIALS_FILE', '')

# Assembled in Task 5 from the committed question-ID maps. Empty until then.
GOOGLE_FORMS = {}
```

`orgreg/urls.py`:

```python
from django.contrib import admin
from django.urls import path

urlpatterns = [
    path('admin/', admin.site.urls),
]
```

`orgreg/wsgi.py`:

```python
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'orgreg.settings')
application = get_wsgi_application()
```

- [ ] **Step 7: Create the app package**

`registration/__init__.py` — empty.
`registration/models.py` — empty.
`registration/admin.py` — empty.

`registration/apps.py`:

```python
from django.apps import AppConfig


class RegistrationConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'registration'
    verbose_name = 'Organization registrations'
```

- [ ] **Step 8: Configure pytest**

`pytest.ini`:

```ini
[pytest]
DJANGO_SETTINGS_MODULE = orgreg.settings
python_files = test_*.py
addopts = -q
```

- [ ] **Step 9: Run tests to verify they pass**

Run: `.venv/bin/pytest`
Expected: 3 passed.

Also run: `.venv/bin/python manage.py check`
Expected: `System check identified no issues (0 silenced).`

- [ ] **Step 10: Write `.env.example`**

```
# Django
DJANGO_SECRET_KEY=change-me
DJANGO_DEBUG=false
DJANGO_ALLOWED_HOSTS=orgreg.example.com

# Seeded by `manage.py create_admin`. The password is read here and never
# committed. Rotating it in Django does not get overwritten on redeploy.
SUPERADMIN_USERNAME=admin
SUPERADMIN_EMAIL=admin@example.com
SUPERADMIN_PASSWORD=

# Google. See the spec, section 10, for the two credential paths.
GOOGLE_CREDENTIALS_FILE=/etc/orgreg/google-credentials.json
GOOGLE_FORM_NEW_ID=
GOOGLE_FORM_KYC_ID=

# Proof uploads. Must not be inside any directory the web server serves.
MEDIA_ROOT=/var/lib/orgreg/media
```

- [ ] **Step 11: Commit**

```bash
git add requirements.txt requirements-dev.txt pytest.ini .env.example manage.py orgreg registration
git commit -m "feat: scaffold the orgreg Django project"
```

---

### Task 2: Models

**Files:**
- Modify: `registration/models.py`
- Create: `registration/migrations/__init__.py`, `registration/migrations/0001_initial.py` (generated)
- Test: `registration/tests/test_models.py`

**Interfaces:**
- Consumes: the `registration` app from Task 1.
- Produces:
  - `Registration` with `Kind.NEW='new'`, `Kind.KYC='kyc'`, `State.PENDING='pending'`, `State.APPROVED='approved'`, `State.REJECTED='rejected'`.
  - `Registration.approve(reviewer, note='') -> bool` and `Registration.reject(reviewer, note) -> bool`; both return `False` and change nothing when the row is not pending, `True` otherwise.
  - `Registration.organization_label -> str` — `name` for a `NEW` row, `organization_name` for a `KYC` row.
  - `SyncCursor` with primary key `form_id` and fields `last_synced_at`, `last_run_at`, `last_error`.

- [ ] **Step 1: Write the failing test**

`registration/tests/test_models.py`:

```python
import datetime

import pytest
from django.contrib.auth.models import User
from django.db import IntegrityError
from django.utils import timezone

from registration.models import Registration, SyncCursor


def make_registration(**kwargs):
    defaults = dict(
        form_id='form-new', response_id='resp-1',
        submitted_at=timezone.now(), raw_response={},
        kind=Registration.Kind.NEW, name='Test Org',
    )
    defaults.update(kwargs)
    return Registration.objects.create(**defaults)


@pytest.mark.django_db
def test_new_registration_starts_pending():
    assert make_registration().state == Registration.State.PENDING


@pytest.mark.django_db
def test_response_id_is_unique():
    make_registration(response_id='dup')
    with pytest.raises(IntegrityError):
        make_registration(response_id='dup')


@pytest.mark.django_db
def test_approve_records_reviewer_and_time():
    reviewer = User.objects.create_user('rev')
    registration = make_registration()

    assert registration.approve(reviewer, 'looks good') is True

    registration.refresh_from_db()
    assert registration.state == Registration.State.APPROVED
    assert registration.reviewer == reviewer
    assert registration.review_note == 'looks good'
    assert registration.reviewed_at is not None


@pytest.mark.django_db
def test_reject_records_note():
    reviewer = User.objects.create_user('rev')
    registration = make_registration()

    assert registration.reject(reviewer, 'proof unreadable') is True

    registration.refresh_from_db()
    assert registration.state == Registration.State.REJECTED
    assert registration.review_note == 'proof unreadable'


@pytest.mark.django_db
def test_approving_a_reviewed_registration_changes_nothing():
    first = User.objects.create_user('first')
    second = User.objects.create_user('second')
    registration = make_registration()
    registration.approve(first, 'yes')

    assert registration.reject(second, 'no') is False

    registration.refresh_from_db()
    assert registration.state == Registration.State.APPROVED
    assert registration.reviewer == first
    assert registration.review_note == 'yes'


@pytest.mark.django_db
def test_organization_label_uses_the_field_matching_the_kind():
    new = make_registration(response_id='a', kind=Registration.Kind.NEW, name='Alpha')
    kyc = make_registration(response_id='b', kind=Registration.Kind.KYC,
                            name='', organization_name='Beta')

    assert new.organization_label == 'Alpha'
    assert kyc.organization_label == 'Beta'


@pytest.mark.django_db
def test_sync_cursor_is_keyed_by_form_id():
    cursor = SyncCursor.objects.create(form_id='form-new')
    assert cursor.pk == 'form-new'
    assert cursor.last_synced_at is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest registration/tests/test_models.py`
Expected: FAIL with `ImportError: cannot import name 'Registration'`.

- [ ] **Step 3: Write the models**

`registration/models.py`:

```python
from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class Registration(models.Model):
    """One response to one of the organization Google Forms, plus its review state.

    Google Forms is the source of truth for what the applicant said; every field
    below that came from a response is a local mirror of it and is never
    validated here. This service cannot see the judge's data, so it cannot check
    a slug collision or an applicant's claim — that judgement is the reviewer's.
    """

    class Kind(models.TextChoices):
        NEW = 'new', _('Register a new organization')
        KYC = 'kyc', _('Verify an existing organization')

    class State(models.TextChoices):
        PENDING = 'pending', _('Pending')
        APPROVED = 'approved', _('Approved')
        REJECTED = 'rejected', _('Rejected')

    # Provenance.
    form_id = models.CharField(_('form'), max_length=64)
    response_id = models.CharField(_('response ID'), max_length=128, unique=True)
    submitted_at = models.DateTimeField(_('submitted'))
    raw_response = models.JSONField(_('raw response'), default=dict)

    kind = models.CharField(_('kind'), max_length=3, choices=Kind.choices)
    state = models.CharField(_('state'), max_length=8, choices=State.choices,
                             default=State.PENDING, db_index=True)

    # Mapped from the response. Blank is always allowed, by design.
    name = models.CharField(_('organization title'), max_length=128, blank=True)
    slug = models.CharField(_('organization slug'), max_length=128, blank=True)
    short_name = models.CharField(_('short name'), max_length=20, blank=True)
    about = models.TextField(_('organization description'), blank=True)
    reason = models.TextField(_('reason'), blank=True)
    organization_name = models.CharField(_('existing organization'), max_length=128, blank=True)
    applicant_name = models.CharField(_('full name'), max_length=128, blank=True)
    facebook = models.CharField(_('Facebook'), max_length=256, blank=True)
    email = models.EmailField(_('email address'), blank=True)
    phone = models.CharField(_('phone number'), max_length=32, blank=True)
    proof_files = models.JSONField(_('proof'), default=list)

    # Review.
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name=_('reviewer'),
                                 null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name='reviewed_registrations')
    reviewed_at = models.DateTimeField(_('review time'), null=True, blank=True)
    review_note = models.TextField(_('review note'), blank=True)

    class Meta:
        ordering = ('-submitted_at',)
        verbose_name = _('registration')
        verbose_name_plural = _('registrations')

    def __str__(self):
        return '%s — %s' % (self.organization_label or '(unnamed)', self.applicant_name)

    @property
    def organization_label(self):
        return self.name if self.kind == self.Kind.NEW else self.organization_name

    @property
    def is_pending(self):
        return self.state == self.State.PENDING

    def _review(self, state, reviewer, note):
        if not self.is_pending:
            return False
        self.state = state
        self.reviewer = reviewer
        self.reviewed_at = timezone.now()
        self.review_note = note
        self.save(update_fields=['state', 'reviewer', 'reviewed_at', 'review_note'])
        return True

    def approve(self, reviewer, note=''):
        """Mark as approved. Returns False and changes nothing if already reviewed."""
        return self._review(self.State.APPROVED, reviewer, note)

    def reject(self, reviewer, note):
        """Mark as rejected. Returns False and changes nothing if already reviewed."""
        return self._review(self.State.REJECTED, reviewer, note)


class SyncCursor(models.Model):
    """Per-form watermark. An optimisation only — deduplication rests on
    Registration.response_id being unique, not on this."""

    form_id = models.CharField(_('form'), max_length=64, primary_key=True)
    last_synced_at = models.DateTimeField(_('synced through'), null=True, blank=True)
    last_run_at = models.DateTimeField(_('last run'), null=True, blank=True)
    last_error = models.TextField(_('last error'), blank=True)

    class Meta:
        verbose_name = _('sync cursor')
        verbose_name_plural = _('sync cursors')

    def __str__(self):
        return self.form_id
```

- [ ] **Step 4: Generate the migration**

Run:

```bash
mkdir -p registration/migrations && touch registration/migrations/__init__.py
.venv/bin/python manage.py makemigrations registration
```

Expected: creates `registration/migrations/0001_initial.py` with `Registration` and `SyncCursor`.

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/bin/pytest registration/tests/test_models.py`
Expected: 7 passed.

- [ ] **Step 6: Commit**

```bash
git add registration/models.py registration/migrations registration/tests/test_models.py
git commit -m "feat: add Registration and SyncCursor models"
```

---

### Task 3: Seed the super administrator

**Files:**
- Create: `registration/management/__init__.py`, `registration/management/commands/__init__.py`, `registration/management/commands/create_admin.py`
- Test: `registration/tests/test_create_admin.py`

**Interfaces:**
- Consumes: `settings.SUPERADMIN_USERNAME/EMAIL/PASSWORD` from Task 1.
- Produces: `manage.py create_admin`, idempotent. Creates the account when absent; when present, forces `is_staff` and `is_superuser` true and leaves the password untouched.

- [ ] **Step 1: Write the failing test**

`registration/tests/test_create_admin.py`:

```python
import pytest
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command


@pytest.mark.django_db
def test_creates_the_account_when_absent(settings):
    settings.SUPERADMIN_USERNAME = 'boss'
    settings.SUPERADMIN_EMAIL = 'boss@example.com'
    settings.SUPERADMIN_PASSWORD = 'a-long-enough-password'

    call_command('create_admin')

    user = User.objects.get(username='boss')
    assert user.is_superuser and user.is_staff
    assert user.check_password('a-long-enough-password')


@pytest.mark.django_db
def test_does_not_reset_an_existing_password(settings):
    settings.SUPERADMIN_USERNAME = 'boss'
    settings.SUPERADMIN_PASSWORD = 'from-the-environment'
    User.objects.create_superuser('boss', 'boss@example.com', 'rotated-by-hand')

    call_command('create_admin')

    assert User.objects.get(username='boss').check_password('rotated-by-hand')


@pytest.mark.django_db
def test_restores_staff_and_superuser_flags(settings):
    settings.SUPERADMIN_USERNAME = 'boss'
    settings.SUPERADMIN_PASSWORD = 'a-long-enough-password'
    User.objects.create_user('boss', 'boss@example.com', 'pw',
                             is_staff=False, is_superuser=False)

    call_command('create_admin')

    user = User.objects.get(username='boss')
    assert user.is_superuser and user.is_staff


@pytest.mark.django_db
def test_running_twice_is_idempotent(settings):
    settings.SUPERADMIN_USERNAME = 'boss'
    settings.SUPERADMIN_PASSWORD = 'a-long-enough-password'

    call_command('create_admin')
    call_command('create_admin')

    assert User.objects.filter(username='boss').count() == 1


@pytest.mark.django_db
def test_refuses_to_create_without_a_password(settings):
    settings.SUPERADMIN_USERNAME = 'boss'
    settings.SUPERADMIN_PASSWORD = ''

    with pytest.raises(CommandError):
        call_command('create_admin')

    assert not User.objects.filter(username='boss').exists()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest registration/tests/test_create_admin.py`
Expected: FAIL with `CommandError: Unknown command: 'create_admin'`.

- [ ] **Step 3: Write the command**

Create `registration/management/__init__.py` and `registration/management/commands/__init__.py`, both empty.

`registration/management/commands/create_admin.py`:

```python
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Create or repair the seeded super administrator. Safe to run on every deploy.'

    def handle(self, *args, **options):
        User = get_user_model()
        username = settings.SUPERADMIN_USERNAME

        user = User.objects.filter(username=username).first()
        if user is None:
            if not settings.SUPERADMIN_PASSWORD:
                raise CommandError(
                    'SUPERADMIN_PASSWORD is not set, so the super administrator '
                    '%r cannot be created.' % username,
                )
            User.objects.create_superuser(
                username, settings.SUPERADMIN_EMAIL, settings.SUPERADMIN_PASSWORD,
            )
            self.stdout.write(self.style.SUCCESS('Created super administrator %r.' % username))
            return

        # The account exists. Never touch the password: it may have been rotated
        # deliberately, and a redeploy must not undo that.
        if not (user.is_staff and user.is_superuser):
            user.is_staff = user.is_superuser = True
            user.save(update_fields=['is_staff', 'is_superuser'])
            self.stdout.write(self.style.WARNING(
                'Restored staff and superuser flags on %r.' % username))
        else:
            self.stdout.write('Super administrator %r is already correct.' % username)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest registration/tests/test_create_admin.py`
Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git add registration/management registration/tests/test_create_admin.py
git commit -m "feat: add create_admin management command"
```

---

### Task 4: Reviewer accounts

**Files:**
- Create: `registration/migrations/0002_reviewers_group.py`
- Modify: `registration/models.py` (append the `Reviewer` proxy)
- Modify: `registration/admin.py`
- Test: `registration/tests/test_reviewers.py`

**Interfaces:**
- Consumes: `Registration` from Task 2.
- Produces:
  - A `Reviewers` auth group holding exactly `view_registration` and `change_registration`.
  - `registration.models.Reviewer`, a proxy of `auth.User`.
  - `ReviewerAdmin`, registered for `Reviewer`, visible only to superusers, whose `save_model` sets `is_staff` and joins `Reviewers`.
  - Module constant `registration.models.REVIEWERS_GROUP = 'Reviewers'`.

- [ ] **Step 1: Write the failing test**

`registration/tests/test_reviewers.py`:

```python
import pytest
from django.contrib.auth.models import Group, User

from registration.models import REVIEWERS_GROUP, Reviewer


@pytest.mark.django_db
def test_reviewers_group_exists_with_exactly_two_permissions():
    group = Group.objects.get(name=REVIEWERS_GROUP)
    codenames = set(group.permissions.values_list('codename', flat=True))
    assert codenames == {'view_registration', 'change_registration'}


@pytest.mark.django_db
def test_reviewers_group_grants_no_user_management():
    group = Group.objects.get(name=REVIEWERS_GROUP)
    assert not group.permissions.filter(content_type__app_label='auth').exists()


@pytest.mark.django_db
def test_saving_a_reviewer_in_the_admin_makes_them_staff_and_joins_the_group(admin_client):
    response = admin_client.post('/admin/registration/reviewer/add/', {
        'username': 'newreviewer',
        'password1': 'a-long-enough-password',
        'password2': 'a-long-enough-password',
    }, follow=True)
    assert response.status_code == 200

    user = User.objects.get(username='newreviewer')
    assert user.is_staff
    assert user.groups.filter(name=REVIEWERS_GROUP).exists()
    assert not user.is_superuser


@pytest.mark.django_db
def test_a_reviewer_cannot_reach_the_reviewers_page(client):
    reviewer = User.objects.create_user('rev', password='pw', is_staff=True)
    reviewer.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
    client.force_login(reviewer)

    assert client.get('/admin/registration/reviewer/').status_code == 403


@pytest.mark.django_db
def test_a_superuser_can_reach_the_reviewers_page(admin_client):
    assert admin_client.get('/admin/registration/reviewer/').status_code == 200


@pytest.mark.django_db
def test_reviewer_proxy_does_not_create_a_second_user_table():
    assert Reviewer._meta.proxy
    assert Reviewer._meta.db_table == User._meta.db_table
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest registration/tests/test_reviewers.py`
Expected: FAIL with `ImportError: cannot import name 'REVIEWERS_GROUP'`.

- [ ] **Step 3: Add the proxy model**

Append to `registration/models.py`:

```python
from django.contrib.auth.models import User

REVIEWERS_GROUP = 'Reviewers'


class Reviewer(User):
    """A staff account that may review registrations and nothing else.

    A proxy of auth.User so the admin can offer a one-field way to create one
    without exposing the full user form, its permission widgets, or any way for
    a reviewer to grant themselves more.
    """

    class Meta:
        proxy = True
        verbose_name = _('reviewer')
        verbose_name_plural = _('reviewers')
```

Note: `from django.contrib.auth.models import User` goes at the top of the file with the other imports, not inline.

- [ ] **Step 4: Write the data migration**

`registration/migrations/0002_reviewers_group.py`:

```python
from django.db import migrations

REVIEWERS_GROUP = 'Reviewers'
PERMISSIONS = ['view_registration', 'change_registration']


def create_reviewers_group(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    ContentType = apps.get_model('contenttypes', 'ContentType')

    content_type, _ = ContentType.objects.get_or_create(
        app_label='registration', model='registration')
    group, _ = Group.objects.get_or_create(name=REVIEWERS_GROUP)

    permissions = [
        Permission.objects.get_or_create(
            codename=codename, content_type=content_type,
            defaults={'name': codename.replace('_', ' ').capitalize()},
        )[0]
        for codename in PERMISSIONS
    ]
    group.permissions.set(permissions)


def delete_reviewers_group(apps, schema_editor):
    apps.get_model('auth', 'Group').objects.filter(name=REVIEWERS_GROUP).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('registration', '0001_initial'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [
        migrations.CreateModel(
            name='Reviewer',
            fields=[],
            options={'proxy': True, 'verbose_name': 'reviewer',
                     'verbose_name_plural': 'reviewers'},
            bases=('auth.user',),
        ),
        migrations.RunPython(create_reviewers_group, delete_reviewers_group),
    ]
```

If `makemigrations` generates the `CreateModel` for the proxy into a separate file, keep that file and move the `RunPython` into it rather than having two migrations.

- [ ] **Step 5: Write the admin**

`registration/admin.py`:

```python
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import Group

from registration.models import REVIEWERS_GROUP, Reviewer

# Reviewers are created through ReviewerAdmin, which constrains what they get.
# The raw Group admin would let someone hand out permissions by hand.
if admin.site.is_registered(Group):
    admin.site.unregister(Group)


@admin.register(Reviewer)
class ReviewerAdmin(UserAdmin):
    """Create a reviewer with a username and a password. Everything else is set
    for them, so nobody has to know which permissions are the right ones."""

    list_display = ('username', 'email', 'is_active', 'last_login')
    list_filter = ('is_active',)
    fieldsets = (
        (None, {'fields': ('username', 'password')}),
        ('Personal info', {'fields': ('first_name', 'last_name', 'email')}),
        ('Access', {'fields': ('is_active',)}),
    )
    add_fieldsets = (
        (None, {'classes': ('wide',), 'fields': ('username', 'password1', 'password2')}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).filter(groups__name=REVIEWERS_GROUP)

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def save_model(self, request, obj, form, change):
        obj.is_staff = True
        obj.is_superuser = False
        super().save_model(request, obj, form, change)
        obj.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `.venv/bin/pytest registration/tests/test_reviewers.py`
Expected: 6 passed.

Then run the whole suite: `.venv/bin/pytest`
Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add registration/models.py registration/admin.py registration/migrations registration/tests/test_reviewers.py
git commit -m "feat: add Reviewers group and reviewer account admin"
```

---

### Task 5: Response field mapping

**Files:**
- Create: `registration/forms_map.py`, `registration/mapping.py`
- Modify: `orgreg/settings.py` (assemble `GOOGLE_FORMS`)
- Test: `registration/tests/test_mapping.py`

**Interfaces:**
- Consumes: `Registration.Kind` from Task 2.
- Produces:
  - `registration.forms_map.NEW_ORG_MAP: dict[str, str]` and `KYC_MAP: dict[str, str]` — question ID to `Registration` field name.
  - `registration.mapping.ProofUpload` — dataclass with `file_id: str`, `name: str`.
  - `registration.mapping.MappedResponse` — dataclass with `response_id: str`, `submitted_at: datetime`, `kind: str`, `form_id: str`, `fields: dict[str, str]`, `uploads: list[ProofUpload]`, `unknown_question_ids: list[str]`, `raw: dict`.
  - `registration.mapping.map_response(response: dict, form_id: str, config: dict) -> MappedResponse`, where `config` is `{'kind': str, 'map': dict[str, str]}`.
  - `settings.GOOGLE_FORMS: dict[str, dict]` keyed by form ID.

- [ ] **Step 1: Write the failing test**

`registration/tests/test_mapping.py`:

```python
import datetime

from registration.mapping import map_response

CONFIG = {
    'kind': 'new',
    'map': {
        'q-name': 'applicant_name',
        'q-email': 'email',
        'q-title': 'name',
        'q-proof': 'proof_files',
    },
}

RESPONSE = {
    'responseId': 'ACYDBNj-abc',
    'createTime': '2026-09-20T03:12:44.123Z',
    'lastSubmittedTime': '2026-09-20T04:00:00.000Z',
    'answers': {
        'q-name': {'questionId': 'q-name',
                   'textAnswers': {'answers': [{'value': 'Nguyen Van A'}]}},
        'q-email': {'questionId': 'q-email',
                    'textAnswers': {'answers': [{'value': 'a@example.com'}]}},
        'q-title': {'questionId': 'q-title',
                    'textAnswers': {'answers': [{'value': 'Alpha Club'}]}},
        'q-proof': {'questionId': 'q-proof',
                    'fileUploadAnswers': {'answers': [
                        {'fileId': 'drive-1', 'fileName': 'cccd.jpg', 'mimeType': 'image/jpeg'},
                        {'fileId': 'drive-2', 'fileName': 'card.pdf', 'mimeType': 'application/pdf'},
                    ]}},
    },
}


def test_maps_text_answers_onto_model_field_names():
    mapped = map_response(RESPONSE, 'form-new', CONFIG)

    assert mapped.fields['applicant_name'] == 'Nguyen Van A'
    assert mapped.fields['email'] == 'a@example.com'
    assert mapped.fields['name'] == 'Alpha Club'


def test_carries_provenance():
    mapped = map_response(RESPONSE, 'form-new', CONFIG)

    assert mapped.response_id == 'ACYDBNj-abc'
    assert mapped.form_id == 'form-new'
    assert mapped.kind == 'new'
    assert mapped.submitted_at == datetime.datetime(
        2026, 9, 20, 4, 0, 0, tzinfo=datetime.timezone.utc)
    assert mapped.raw == RESPONSE


def test_collects_file_uploads_separately_from_fields():
    mapped = map_response(RESPONSE, 'form-new', CONFIG)

    assert [(u.file_id, u.name) for u in mapped.uploads] == [
        ('drive-1', 'cccd.jpg'), ('drive-2', 'card.pdf')]
    assert 'proof_files' not in mapped.fields


def test_an_unknown_question_id_is_reported_not_raised():
    response = dict(RESPONSE, answers=dict(RESPONSE['answers'], **{
        'q-surprise': {'questionId': 'q-surprise',
                       'textAnswers': {'answers': [{'value': 'hello'}]}},
    }))

    mapped = map_response(response, 'form-new', CONFIG)

    assert mapped.unknown_question_ids == ['q-surprise']
    assert mapped.fields['applicant_name'] == 'Nguyen Van A'


def test_a_missing_answer_simply_does_not_appear():
    response = dict(RESPONSE, answers={'q-name': RESPONSE['answers']['q-name']})

    mapped = map_response(response, 'form-new', CONFIG)

    assert mapped.fields == {'applicant_name': 'Nguyen Van A'}
    assert mapped.uploads == []


def test_a_multi_value_answer_is_joined():
    response = dict(RESPONSE, answers={
        'q-name': {'questionId': 'q-name', 'textAnswers': {
            'answers': [{'value': 'one'}, {'value': 'two'}]}},
    })

    mapped = map_response(response, 'form-new', CONFIG)

    assert mapped.fields['applicant_name'] == 'one, two'


def test_falls_back_to_create_time_when_there_is_no_last_submitted_time():
    response = {k: v for k, v in RESPONSE.items() if k != 'lastSubmittedTime'}

    mapped = map_response(response, 'form-new', CONFIG)

    assert mapped.submitted_at == datetime.datetime(
        2026, 9, 20, 3, 12, 44, 123000, tzinfo=datetime.timezone.utc)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest registration/tests/test_mapping.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'registration.mapping'`.

- [ ] **Step 3: Write the mapper**

`registration/mapping.py`:

```python
"""Turn a Google Forms API response into something the model can store.

Answers arrive keyed by opaque question IDs such as `2f8c1a3b`, never by the
question text, so the mapping lives in configuration. That mapping will drift
the day somebody edits a form, which is why nothing here raises on an
unrecognised question: the caller records the whole payload regardless, so
drift is repairable by backfill rather than being data loss.
"""

import dataclasses
import datetime

# The field that file upload answers feed, which is populated from
# MappedResponse.uploads rather than from MappedResponse.fields.
PROOF_FIELD = 'proof_files'


@dataclasses.dataclass(frozen=True)
class ProofUpload:
    file_id: str
    name: str


@dataclasses.dataclass(frozen=True)
class MappedResponse:
    response_id: str
    form_id: str
    kind: str
    submitted_at: datetime.datetime
    fields: dict
    uploads: list
    unknown_question_ids: list
    raw: dict


def _parse_time(value):
    # Google sends RFC 3339 with a trailing Z, which fromisoformat rejects
    # before Python 3.11 and accepts after. Normalise it either way.
    return datetime.datetime.fromisoformat(value.replace('Z', '+00:00'))


def map_response(response, form_id, config):
    """Map one `forms.responses.list` entry. Never raises on unexpected content."""
    field_map = config['map']
    fields = {}
    uploads = []
    unknown = []

    for question_id, answer in (response.get('answers') or {}).items():
        field = field_map.get(question_id)
        if field is None:
            unknown.append(question_id)
            continue

        if 'fileUploadAnswers' in answer:
            for upload in answer['fileUploadAnswers'].get('answers', []):
                uploads.append(ProofUpload(file_id=upload['fileId'],
                                           name=upload.get('fileName', upload['fileId'])))
        elif field != PROOF_FIELD:
            values = [a.get('value', '') for a in
                      answer.get('textAnswers', {}).get('answers', [])]
            fields[field] = ', '.join(v for v in values if v)

    submitted = response.get('lastSubmittedTime') or response['createTime']

    return MappedResponse(
        response_id=response['responseId'],
        form_id=form_id,
        kind=config['kind'],
        submitted_at=_parse_time(submitted),
        fields=fields,
        uploads=uploads,
        unknown_question_ids=sorted(unknown),
        raw=response,
    )
```

- [ ] **Step 4: Write the committed question maps**

`registration/forms_map.py`:

```python
"""Question ID to Registration field, one map per Google Form.

These IDs are not secret, so they live in version control where a change to
them is reviewable. The form IDs that select which environment's forms to read
come from the environment instead — see orgreg/settings.py.

To fill these in: open the form, then
    GET https://forms.googleapis.com/v1/forms/<formId>
and read `items[].questionItem.question.questionId` alongside each title.
A question ID that is not listed here is logged as a warning on every sync and
its answer is kept in Registration.raw_response.
"""

# Form: "Đăng ký tổ chức mới" / Register a new organization
NEW_ORG_MAP = {
    # '<questionId>': '<Registration field>',
    # 'REPLACE_ME_applicant_name': 'applicant_name',
    # 'REPLACE_ME_email': 'email',
    # 'REPLACE_ME_facebook': 'facebook',
    # 'REPLACE_ME_phone': 'phone',
    # 'REPLACE_ME_name': 'name',
    # 'REPLACE_ME_slug': 'slug',
    # 'REPLACE_ME_short_name': 'short_name',
    # 'REPLACE_ME_about': 'about',
    # 'REPLACE_ME_reason': 'reason',
    # 'REPLACE_ME_proof': 'proof_files',
}

# Form: "Xác minh tổ chức" / Verify an existing organization
KYC_MAP = {
    # 'REPLACE_ME_applicant_name': 'applicant_name',
    # 'REPLACE_ME_email': 'email',
    # 'REPLACE_ME_facebook': 'facebook',
    # 'REPLACE_ME_phone': 'phone',
    # 'REPLACE_ME_organization_name': 'organization_name',
    # 'REPLACE_ME_proof': 'proof_files',
}
```

The commented entries are the complete expected field set, left commented because the real question IDs do not exist until the forms are built. Task 13 covers filling them in.

- [ ] **Step 5: Assemble `GOOGLE_FORMS` in settings**

In `orgreg/settings.py`, replace `GOOGLE_FORMS = {}` with:

```python
from registration.forms_map import KYC_MAP, NEW_ORG_MAP  # noqa: E402  (after BASE_DIR)

# Form IDs come from the environment so staging can point at test forms; the
# question maps are committed so a change to them is reviewable.
GOOGLE_FORMS = {
    form_id: config
    for form_id, config in (
        (os.environ.get('GOOGLE_FORM_NEW_ID', ''), {'kind': 'new', 'map': NEW_ORG_MAP}),
        (os.environ.get('GOOGLE_FORM_KYC_ID', ''), {'kind': 'kyc', 'map': KYC_MAP}),
    )
    if form_id
}
```

Put the import at the top of `settings.py` with the others. Importing `registration.forms_map` from settings is safe because that module imports nothing from Django.

- [ ] **Step 6: Run tests to verify they pass**

Run: `.venv/bin/pytest registration/tests/test_mapping.py`
Expected: 7 passed.

Run: `.venv/bin/python manage.py check`
Expected: no issues.

- [ ] **Step 7: Commit**

```bash
git add registration/mapping.py registration/forms_map.py orgreg/settings.py registration/tests/test_mapping.py
git commit -m "feat: map Google Forms answers onto Registration fields"
```

---

### Task 6: Google API client

**Files:**
- Create: `registration/google.py`
- Create: `registration/tests/fakes.py`
- Test: `registration/tests/test_google.py`

**Interfaces:**
- Consumes: `settings.GOOGLE_CREDENTIALS_FILE` from Task 1.
- Produces:
  - `registration.google.GoogleClient` with `list_responses(form_id: str, since: datetime | None) -> Iterator[dict]` and `download_file(file_id: str) -> bytes`.
  - `registration.google.build_client() -> GoogleClient`.
  - `registration.google.SCOPES: list[str]`.
  - `registration.google.RETRYABLE_STATUSES: set[int]` and
    `registration.google.call_with_retry(operation, *, attempts=5, sleep=time.sleep)`,
    which retries a transient Google failure with exponential backoff and
    re-raises anything else immediately.
  - `registration.tests.fakes.FakeGoogleClient(responses: dict[str, list[dict]], files: dict[str, bytes], fail_files: set[str] = frozenset())` with the same two methods, plus `.downloaded: list[str]` recording every requested file ID.

- [ ] **Step 1: Write the failing test**

`registration/tests/test_google.py`:

```python
import datetime

import pytest

from registration.google import SCOPES, GoogleClient, call_with_retry
from registration.tests.fakes import FakeGoogleClient, FakeHttpError


def test_scopes_are_read_only():
    assert SCOPES == [
        'https://www.googleapis.com/auth/forms.responses.readonly',
        'https://www.googleapis.com/auth/drive.readonly',
    ]


def test_since_is_formatted_as_an_rfc3339_filter():
    since = datetime.datetime(2026, 9, 20, 4, 0, tzinfo=datetime.timezone.utc)
    assert GoogleClient.build_filter(since) == 'timestamp > "2026-09-20T04:00:00Z"'


def test_no_since_means_no_filter():
    assert GoogleClient.build_filter(None) is None


def test_retries_a_transient_failure_then_succeeds():
    calls = []
    slept = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise FakeHttpError(503)
        return 'done'

    assert call_with_retry(flaky, sleep=slept.append) == 'done'
    assert len(calls) == 3
    assert slept == [1, 2]          # exponential, and it actually waited


def test_gives_up_after_the_attempt_limit_and_re_raises():
    def always_503():
        raise FakeHttpError(503)

    with pytest.raises(FakeHttpError):
        call_with_retry(always_503, attempts=3, sleep=lambda _s: None)


def test_does_not_retry_a_permission_error():
    calls = []

    def forbidden():
        calls.append(1)
        raise FakeHttpError(403)

    with pytest.raises(FakeHttpError):
        call_with_retry(forbidden, sleep=lambda _s: None)
    assert len(calls) == 1          # 403 will never fix itself


def test_fake_client_yields_the_responses_it_was_given():
    fake = FakeGoogleClient(responses={'form-a': [{'responseId': 'r1'}]}, files={})
    assert [r['responseId'] for r in fake.list_responses('form-a', None)] == ['r1']


def test_fake_client_returns_file_bytes_and_records_the_request():
    fake = FakeGoogleClient(responses={}, files={'drive-1': b'JPEGDATA'})

    assert fake.download_file('drive-1') == b'JPEGDATA'
    assert fake.downloaded == ['drive-1']


def test_fake_client_raises_for_a_file_marked_as_failing():
    fake = FakeGoogleClient(responses={}, files={'drive-1': b'x'}, fail_files={'drive-1'})

    try:
        fake.download_file('drive-1')
    except Exception as e:
        assert 'drive-1' in str(e)
    else:
        raise AssertionError('expected a failure')
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest registration/tests/test_google.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'registration.google'`.

- [ ] **Step 3: Write the client**

`registration/google.py`:

```python
"""Thin wrappers over the two Google APIs this service reads.

Deliberately thin: everything interesting is in sync.py, which is tested
against FakeGoogleClient so no test needs a credential or a network.
"""

import datetime
import io
import logging
import time

from django.conf import settings

logger = logging.getLogger(__name__)

SCOPES = [
    'https://www.googleapis.com/auth/forms.responses.readonly',
    'https://www.googleapis.com/auth/drive.readonly',
]


class GoogleClient:
    def __init__(self, forms_service, drive_service):
        self._forms = forms_service
        self._drive = drive_service

    @staticmethod
    def build_filter(since):
        """The Forms API filter grammar accepts only `timestamp > "<RFC3339>"`."""
        if since is None:
            return None
        return 'timestamp > "%s"' % since.astimezone(
            datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

    def list_responses(self, form_id, since):
        """Yield every response newer than `since`, following pagination."""
        request_args = {'formId': form_id}
        response_filter = self.build_filter(since)
        if response_filter:
            request_args['filter'] = response_filter

        page_token = None
        while True:
            if page_token:
                request_args['pageToken'] = page_token
            page = call_with_retry(
                lambda: self._forms.forms().responses().list(**request_args).execute())
            yield from page.get('responses', [])
            page_token = page.get('nextPageToken')
            if not page_token:
                return

    def download_file(self, file_id):
        """Return the bytes of one Drive file."""
        from googleapiclient.http import MediaIoBaseDownload

        buffer = io.BytesIO()
        downloader = MediaIoBaseDownload(
            buffer, self._drive.files().get_media(fileId=file_id))
        done = False
        while not done:
            _status, done = call_with_retry(downloader.next_chunk)
        return buffer.getvalue()


RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


def _status_of(error):
    """The HTTP status behind a googleapiclient error, or None if it is not one."""
    response = getattr(error, 'resp', None)
    status = getattr(response, 'status', None)
    if status is None:
        status = getattr(error, 'status_code', None)
    try:
        return int(status)
    except (TypeError, ValueError):
        return None


def call_with_retry(operation, *, attempts=5, sleep=time.sleep):
    """Run `operation`, retrying transient Google failures with backoff.

    Only rate limiting and server errors are retried. A 401, 403 or 404 means
    the credentials or the form ID are wrong, and waiting will not fix it, so
    those surface immediately rather than delaying the rest of the batch.
    """
    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except Exception as error:
            status = _status_of(error)
            if status not in RETRYABLE_STATUSES or attempt == attempts:
                raise
            delay = 2 ** (attempt - 1)
            logger.warning('Google returned %s; retrying in %ss (attempt %d of %d)',
                           status, delay, attempt, attempts)
            sleep(delay)


def build_client():
    """Build a GoogleClient from the configured credentials file."""
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    if not settings.GOOGLE_CREDENTIALS_FILE:
        raise RuntimeError('GOOGLE_CREDENTIALS_FILE is not set.')

    credentials = service_account.Credentials.from_service_account_file(
        settings.GOOGLE_CREDENTIALS_FILE, scopes=SCOPES)

    return GoogleClient(
        forms_service=build('forms', 'v1', credentials=credentials, cache_discovery=False),
        drive_service=build('drive', 'v3', credentials=credentials, cache_discovery=False),
    )
```

- [ ] **Step 4: Write the fake**

`registration/tests/fakes.py`:

```python
"""A stand-in for GoogleClient. No test in this project touches the network."""


class FakeGoogleDownloadError(Exception):
    pass


class FakeHttpError(Exception):
    """Shaped like a googleapiclient.errors.HttpError: it carries resp.status."""

    class _Resp:
        def __init__(self, status):
            self.status = status

    def __init__(self, status):
        super().__init__('HTTP %s' % status)
        self.resp = self._Resp(status)


class FakeGoogleClient:
    def __init__(self, responses, files, fail_files=frozenset()):
        self.responses = responses          # form_id -> list of response dicts
        self.files = files                  # file_id -> bytes
        self.fail_files = set(fail_files)   # file_ids that raise on download
        self.downloaded = []                # every file_id requested, in order
        self.listed = []                    # every (form_id, since) pair

    def list_responses(self, form_id, since):
        self.listed.append((form_id, since))
        for response in self.responses.get(form_id, []):
            yield response

    def download_file(self, file_id):
        self.downloaded.append(file_id)
        if file_id in self.fail_files:
            raise FakeGoogleDownloadError('cannot download %s' % file_id)
        return self.files[file_id]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/bin/pytest registration/tests/test_google.py`
Expected: 9 passed.

- [ ] **Step 6: Commit**

```bash
git add registration/google.py registration/tests/fakes.py registration/tests/test_google.py
git commit -m "feat: add Google client with transient-failure retry and a test fake"
```

---

### Task 7: Sync engine

**Files:**
- Create: `registration/sync.py`
- Test: `registration/tests/test_sync.py`

**Interfaces:**
- Consumes: `MappedResponse`/`map_response` (Task 5), `FakeGoogleClient` (Task 6), `Registration`/`SyncCursor` (Task 2).
- Produces:
  - `registration.sync.SyncResult` — dataclass with `form_id: str`, `created: int`, `updated: int`, `skipped: int`, `failed: int`, `errors: list[str]`, and property `ok: bool` (`failed == 0 and not errors`).
  - `registration.sync.import_response(mapped: MappedResponse, client) -> tuple[Registration, str]` where the second element is one of `'created'`, `'updated'`, `'skipped'`.
  - `registration.sync.sync_form(form_id: str, config: dict, client, *, since=None, full=False) -> SyncResult`.
  - `registration.sync.sync_all(client, *, form_ids=None, since=None, full=False) -> list[SyncResult]`.
  - `registration.sync.store_proof_files(mapped, client) -> list[dict]` producing the entry shape fixed at the top of this plan.
  - `registration.sync.retry_proof_files(client) -> SyncResult`.

- [ ] **Step 1: Write the failing test**

`registration/tests/test_sync.py`:

```python
import datetime

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from registration.models import Registration, SyncCursor
from registration.sync import retry_proof_files, sync_all, sync_form
from registration.tests.fakes import FakeGoogleClient

CONFIG = {'kind': 'new', 'map': {'q-name': 'applicant_name', 'q-proof': 'proof_files'}}


def response(response_id, name='Nguyen Van A', submitted='2026-09-20T04:00:00Z', files=()):
    answers = {'q-name': {'questionId': 'q-name',
                          'textAnswers': {'answers': [{'value': name}]}}}
    if files:
        answers['q-proof'] = {'questionId': 'q-proof', 'fileUploadAnswers': {
            'answers': [{'fileId': f, 'fileName': f + '.jpg'} for f in files]}}
    return {'responseId': response_id, 'createTime': submitted,
            'lastSubmittedTime': submitted, 'answers': answers}


@pytest.mark.django_db
def test_a_fresh_sync_creates_rows():
    client = FakeGoogleClient({'form-new': [response('r1'), response('r2')]}, {})

    result = sync_form('form-new', CONFIG, client)

    assert (result.created, result.updated, result.failed) == (2, 0, 0)
    assert Registration.objects.count() == 2
    assert Registration.objects.get(response_id='r1').applicant_name == 'Nguyen Van A'
    assert Registration.objects.get(response_id='r1').kind == Registration.Kind.NEW


@pytest.mark.django_db
def test_running_the_sync_twice_imports_nothing_the_second_time():
    client = FakeGoogleClient({'form-new': [response('r1')]}, {})
    sync_form('form-new', CONFIG, client)

    result = sync_form('form-new', CONFIG, client, full=True)

    assert (result.created, result.updated) == (0, 1)
    assert Registration.objects.count() == 1


@pytest.mark.django_db
def test_an_edited_response_updates_a_pending_row():
    client = FakeGoogleClient({'form-new': [response('r1', name='Old')]}, {})
    sync_form('form-new', CONFIG, client)

    client.responses['form-new'] = [response('r1', name='New')]
    sync_form('form-new', CONFIG, client, full=True)

    assert Registration.objects.get(response_id='r1').applicant_name == 'New'


@pytest.mark.django_db
def test_an_edited_response_does_not_touch_a_reviewed_row():
    client = FakeGoogleClient({'form-new': [response('r1', name='Old')]}, {})
    sync_form('form-new', CONFIG, client)
    reviewer = User.objects.create_user('rev')
    Registration.objects.get(response_id='r1').approve(reviewer, 'fine')

    client.responses['form-new'] = [response('r1', name='Tampered')]
    result = sync_form('form-new', CONFIG, client, full=True)

    registration = Registration.objects.get(response_id='r1')
    assert registration.applicant_name == 'Old'
    assert registration.state == Registration.State.APPROVED
    assert result.skipped == 1


@pytest.mark.django_db
def test_an_unknown_question_id_does_not_fail_the_import():
    broken = response('r1')
    broken['answers']['q-surprise'] = {'questionId': 'q-surprise',
                                       'textAnswers': {'answers': [{'value': 'hi'}]}}
    client = FakeGoogleClient({'form-new': [broken]}, {})

    result = sync_form('form-new', CONFIG, client)

    assert result.created == 1 and result.failed == 0
    assert Registration.objects.get(response_id='r1').raw_response == broken


@pytest.mark.django_db
def test_a_malformed_response_is_recorded_and_the_batch_continues():
    client = FakeGoogleClient({'form-new': [{'no': 'responseId'}, response('r2')]}, {})

    result = sync_form('form-new', CONFIG, client)

    assert result.created == 1
    assert result.failed == 1
    assert result.ok is False
    assert Registration.objects.filter(response_id='r2').exists()


@pytest.mark.django_db
def test_proof_files_are_downloaded_and_recorded():
    client = FakeGoogleClient({'form-new': [response('r1', files=['drive-1'])]},
                              {'drive-1': b'JPEGDATA'})

    sync_form('form-new', CONFIG, client)

    entries = Registration.objects.get(response_id='r1').proof_files
    assert len(entries) == 1
    assert entries[0]['file_id'] == 'drive-1'
    assert entries[0]['path'].startswith('proof/')
    assert entries[0]['path'].endswith('.jpg')


@pytest.mark.django_db
def test_a_failed_download_still_creates_the_row_with_a_drive_url():
    client = FakeGoogleClient({'form-new': [response('r1', files=['drive-1'])]},
                              {'drive-1': b'x'}, fail_files={'drive-1'})

    result = sync_form('form-new', CONFIG, client)

    assert result.created == 1
    entry = Registration.objects.get(response_id='r1').proof_files[0]
    assert 'path' not in entry
    assert entry['url'] == 'https://drive.google.com/file/d/drive-1/view'
    assert entry['error']


@pytest.mark.django_db
def test_retry_files_downloads_what_failed_before():
    client = FakeGoogleClient({'form-new': [response('r1', files=['drive-1'])]},
                              {'drive-1': b'JPEGDATA'}, fail_files={'drive-1'})
    sync_form('form-new', CONFIG, client)

    client.fail_files.clear()
    retry_proof_files(client)

    entry = Registration.objects.get(response_id='r1').proof_files[0]
    assert entry['path'].startswith('proof/')
    assert 'error' not in entry


@pytest.mark.django_db
def test_the_watermark_advances_to_the_newest_response_seen():
    client = FakeGoogleClient({'form-new': [
        response('r1', submitted='2026-09-20T04:00:00Z'),
        response('r2', submitted='2026-09-21T09:30:00Z'),
    ]}, {})

    sync_form('form-new', CONFIG, client)

    cursor = SyncCursor.objects.get(form_id='form-new')
    assert cursor.last_synced_at == datetime.datetime(
        2026, 9, 21, 9, 30, tzinfo=datetime.timezone.utc)
    assert cursor.last_run_at is not None
    assert cursor.last_error == ''


@pytest.mark.django_db
def test_the_next_poll_asks_from_the_watermark_minus_the_overlap(settings):
    settings.SYNC_OVERLAP = datetime.timedelta(minutes=5)
    client = FakeGoogleClient({'form-new': [
        response('r1', submitted='2026-09-20T04:00:00Z')]}, {})
    sync_form('form-new', CONFIG, client)

    sync_form('form-new', CONFIG, client)

    _form_id, since = client.listed[-1]
    assert since == datetime.datetime(2026, 9, 20, 3, 55, tzinfo=datetime.timezone.utc)


@pytest.mark.django_db
def test_full_ignores_the_watermark():
    client = FakeGoogleClient({'form-new': [response('r1')]}, {})
    sync_form('form-new', CONFIG, client)

    sync_form('form-new', CONFIG, client, full=True)

    assert client.listed[-1][1] is None


@pytest.mark.django_db
def test_the_watermark_does_not_advance_when_listing_raises():
    class Exploding(FakeGoogleClient):
        def list_responses(self, form_id, since):
            raise RuntimeError('Google is down')
            yield  # pragma: no cover  — makes this a generator

    client = Exploding({'form-new': []}, {})

    result = sync_form('form-new', CONFIG, client)

    assert result.ok is False
    cursor = SyncCursor.objects.get(form_id='form-new')
    assert cursor.last_synced_at is None
    assert 'Google is down' in cursor.last_error


@pytest.mark.django_db
def test_sync_all_covers_every_configured_form(settings):
    settings.GOOGLE_FORMS = {
        'form-new': {'kind': 'new', 'map': {'q-name': 'applicant_name'}},
        'form-kyc': {'kind': 'kyc', 'map': {'q-name': 'applicant_name'}},
    }
    client = FakeGoogleClient(
        {'form-new': [response('r1')], 'form-kyc': [response('r2')]}, {})

    results = sync_all(client)

    assert {r.form_id for r in results} == {'form-new', 'form-kyc'}
    assert Registration.objects.get(response_id='r2').kind == Registration.Kind.KYC


@pytest.mark.django_db
def test_sync_all_can_be_limited_to_one_form(settings):
    settings.GOOGLE_FORMS = {
        'form-new': {'kind': 'new', 'map': {'q-name': 'applicant_name'}},
        'form-kyc': {'kind': 'kyc', 'map': {'q-name': 'applicant_name'}},
    }
    client = FakeGoogleClient(
        {'form-new': [response('r1')], 'form-kyc': [response('r2')]}, {})

    sync_all(client, form_ids=['form-kyc'])

    assert Registration.objects.filter(response_id='r2').exists()
    assert not Registration.objects.filter(response_id='r1').exists()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest registration/tests/test_sync.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'registration.sync'`.

- [ ] **Step 3: Write the sync engine**

`registration/sync.py`:

```python
"""Mirror Google Form responses into Registration rows.

Two rules shape everything here. A submission must never be lost: one bad
response, one unmappable question or one unreachable Drive file must not stop
the batch or discard what did arrive. And a decision must never be silently
undone: once a reviewer has acted, a later edit by the respondent is recorded
as a warning rather than written over their judgement.
"""

import dataclasses
import logging
import os
import uuid

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from registration.mapping import map_response
from registration.models import Registration, SyncCursor

logger = logging.getLogger(__name__)

DRIVE_VIEW_URL = 'https://drive.google.com/file/d/%s/view'


@dataclasses.dataclass
class SyncResult:
    form_id: str
    created: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    errors: list = dataclasses.field(default_factory=list)

    @property
    def ok(self):
        return self.failed == 0 and not self.errors

    def __str__(self):
        return ('%s: %d created, %d updated, %d skipped, %d failed'
                % (self.form_id, self.created, self.updated, self.skipped, self.failed))


def _store_bytes(name, content):
    """Write one proof file under MEDIA_ROOT and return its relative path."""
    extension = os.path.splitext(name)[1].lower()
    relative = os.path.join(settings.PROOF_DIR, '%s%s' % (uuid.uuid4(), extension))
    absolute = os.path.join(settings.MEDIA_ROOT, relative)
    os.makedirs(os.path.dirname(absolute), exist_ok=True)
    with open(absolute, 'wb') as handle:
        handle.write(content)
    return relative


def _download_one(upload, client):
    """Return the entry for one upload. A failure yields a Drive link, not an
    exception: the reviewer can still follow it, and --retry-files can fix it."""
    entry = {'file_id': upload.file_id, 'name': upload.name}
    try:
        entry['path'] = _store_bytes(upload.name, client.download_file(upload.file_id))
    except Exception as error:
        logger.warning('Could not download proof file %s: %s', upload.file_id, error)
        entry['url'] = DRIVE_VIEW_URL % upload.file_id
        entry['error'] = str(error)
    return entry


def store_proof_files(mapped, client):
    return [_download_one(upload, client) for upload in mapped.uploads]


def import_response(mapped, client):
    """Create or update one Registration. Returns (row, 'created'|'updated'|'skipped')."""
    if mapped.unknown_question_ids:
        logger.warning('Form %s: unmapped question IDs %s — answers kept in raw_response',
                       mapped.form_id, ', '.join(mapped.unknown_question_ids))

    with transaction.atomic():
        existing = Registration.objects.select_for_update().filter(
            response_id=mapped.response_id).first()

        if existing is not None and not existing.is_pending:
            logger.warning('Response %s changed after it was %s — leaving it alone',
                           mapped.response_id, existing.state)
            return existing, 'skipped'

        values = {
            'form_id': mapped.form_id,
            'kind': mapped.kind,
            'submitted_at': mapped.submitted_at,
            'raw_response': mapped.raw,
        }
        values.update(mapped.fields)

        if existing is None:
            values['proof_files'] = store_proof_files(mapped, client)
            return Registration.objects.create(response_id=mapped.response_id, **values), 'created'

        if not existing.proof_files and mapped.uploads:
            values['proof_files'] = store_proof_files(mapped, client)
        for field, value in values.items():
            setattr(existing, field, value)
        existing.save()
        return existing, 'updated'


def sync_form(form_id, config, client, *, since=None, full=False):
    result = SyncResult(form_id=form_id)
    cursor, _created = SyncCursor.objects.get_or_create(form_id=form_id)

    if full:
        query_from = None
    elif since is not None:
        query_from = since
    elif cursor.last_synced_at is not None:
        query_from = cursor.last_synced_at - settings.SYNC_OVERLAP
    else:
        query_from = None

    newest = cursor.last_synced_at
    try:
        for response in client.list_responses(form_id, query_from):
            try:
                mapped = map_response(response, form_id, config)
                _row, outcome = import_response(mapped, client)
                setattr(result, outcome, getattr(result, outcome) + 1)
                if newest is None or mapped.submitted_at > newest:
                    newest = mapped.submitted_at
            except Exception as error:
                # One bad response must never cost us the rest of the batch.
                logger.exception('Form %s: failed to import a response', form_id)
                result.failed += 1
                result.errors.append(repr(error))
    except Exception as error:
        # Listing itself failed. Leave the watermark alone so the next run retries.
        logger.exception('Form %s: failed to list responses', form_id)
        result.errors.append(repr(error))
        cursor.last_run_at = timezone.now()
        cursor.last_error = str(error)
        cursor.save()
        return result

    cursor.last_synced_at = newest
    cursor.last_run_at = timezone.now()
    cursor.last_error = '' if result.ok else '; '.join(result.errors)
    cursor.save()
    return result


def sync_all(client, *, form_ids=None, since=None, full=False):
    forms = settings.GOOGLE_FORMS
    selected = form_ids or list(forms)
    return [sync_form(form_id, forms[form_id], client, since=since, full=full)
            for form_id in selected]


def retry_proof_files(client):
    """Re-attempt every proof file that has no local copy."""
    result = SyncResult(form_id='(retry-files)')
    for registration in Registration.objects.exclude(proof_files=[]):
        entries = registration.proof_files
        if all('path' in entry for entry in entries):
            continue

        repaired = []
        for entry in entries:
            if 'path' in entry:
                repaired.append(entry)
                continue
            try:
                path = _store_bytes(entry['name'], client.download_file(entry['file_id']))
            except Exception as error:
                logger.warning('Still cannot download %s: %s', entry['file_id'], error)
                result.failed += 1
                result.errors.append(repr(error))
                repaired.append(entry)
            else:
                repaired.append({'file_id': entry['file_id'], 'name': entry['name'],
                                 'path': path})
        registration.proof_files = repaired
        registration.save(update_fields=['proof_files'])
        result.updated += 1
    return result
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest registration/tests/test_sync.py`
Expected: 15 passed.

Note: `MEDIA_ROOT` is written to during these tests. Add a fixture in `registration/tests/conftest.py` so files land in a temporary directory:

```python
import pytest


@pytest.fixture(autouse=True)
def isolated_media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / 'media'
    return settings.MEDIA_ROOT
```

- [ ] **Step 5: Run the whole suite**

Run: `.venv/bin/pytest`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add registration/sync.py registration/tests/test_sync.py registration/tests/conftest.py
git commit -m "feat: add the Google Forms sync engine"
```

---

### Task 8: The sync command

**Files:**
- Create: `registration/management/commands/sync_responses.py`
- Test: `registration/tests/test_sync_command.py`

**Interfaces:**
- Consumes: `sync_all`, `retry_proof_files`, `SyncResult` (Task 7); `build_client` (Task 6).
- Produces: `manage.py sync_responses [--form ID ...] [--since ISO8601] [--full] [--retry-files]`, exiting non-zero when any result is not `ok`.

- [ ] **Step 1: Write the failing test**

`registration/tests/test_sync_command.py`:

```python
import datetime
from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from registration.models import Registration
from registration.tests.fakes import FakeGoogleClient

FORMS = {'form-new': {'kind': 'new', 'map': {'q-name': 'applicant_name'}}}


def response(response_id, submitted='2026-09-20T04:00:00Z'):
    return {'responseId': response_id, 'createTime': submitted,
            'lastSubmittedTime': submitted,
            'answers': {'q-name': {'questionId': 'q-name',
                                   'textAnswers': {'answers': [{'value': 'A'}]}}}}


@pytest.fixture
def patched_client(monkeypatch):
    client = FakeGoogleClient({'form-new': [response('r1')]}, {})
    monkeypatch.setattr('registration.management.commands.sync_responses.build_client',
                        lambda: client)
    return client


@pytest.mark.django_db
def test_imports_responses(settings, patched_client):
    settings.GOOGLE_FORMS = FORMS
    out = StringIO()

    call_command('sync_responses', stdout=out)

    assert Registration.objects.count() == 1
    assert '1 created' in out.getvalue()


@pytest.mark.django_db
def test_exits_non_zero_when_a_response_fails(settings, monkeypatch):
    settings.GOOGLE_FORMS = FORMS
    client = FakeGoogleClient({'form-new': [{'bad': 'response'}]}, {})
    monkeypatch.setattr('registration.management.commands.sync_responses.build_client',
                        lambda: client)

    with pytest.raises(CommandError):
        call_command('sync_responses')


@pytest.mark.django_db
def test_form_option_limits_which_forms_are_read(settings, patched_client):
    settings.GOOGLE_FORMS = dict(FORMS, **{
        'form-kyc': {'kind': 'kyc', 'map': {'q-name': 'applicant_name'}}})

    call_command('sync_responses', form=['form-new'])

    assert [f for f, _since in patched_client.listed] == ['form-new']


@pytest.mark.django_db
def test_an_unknown_form_id_is_rejected(settings, patched_client):
    settings.GOOGLE_FORMS = FORMS

    with pytest.raises(CommandError):
        call_command('sync_responses', form=['form-nope'])


@pytest.mark.django_db
def test_since_is_passed_through(settings, patched_client):
    settings.GOOGLE_FORMS = FORMS

    call_command('sync_responses', since='2026-09-01T00:00:00Z')

    assert patched_client.listed[-1][1] == datetime.datetime(
        2026, 9, 1, tzinfo=datetime.timezone.utc)


@pytest.mark.django_db
def test_retry_files_does_not_list_responses(settings, patched_client):
    settings.GOOGLE_FORMS = FORMS

    call_command('sync_responses', retry_files=True)

    assert patched_client.listed == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest registration/tests/test_sync_command.py`
Expected: FAIL with `CommandError: Unknown command: 'sync_responses'`.

- [ ] **Step 3: Write the command**

`registration/management/commands/sync_responses.py`:

```python
import datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from registration.google import build_client
from registration.sync import retry_proof_files, sync_all


class Command(BaseCommand):
    help = 'Mirror new Google Form responses into the review queue.'

    def add_arguments(self, parser):
        parser.add_argument('--form', action='append', dest='form',
                            help='Only sync this form ID. Repeatable.')
        parser.add_argument('--since', dest='since',
                            help='Read responses newer than this RFC 3339 timestamp, '
                                 'ignoring the stored watermark.')
        parser.add_argument('--full', action='store_true',
                            help='Read every response, ignoring the watermark. Safe: '
                                 'response IDs are unique, so nothing is duplicated.')
        parser.add_argument('--retry-files', action='store_true', dest='retry_files',
                            help='Do not read responses; only re-attempt proof file '
                                 'downloads that failed earlier.')

    def handle(self, *args, **options):
        client = build_client()

        if options['retry_files']:
            results = [retry_proof_files(client)]
        else:
            form_ids = options['form']
            if form_ids:
                unknown = [f for f in form_ids if f not in settings.GOOGLE_FORMS]
                if unknown:
                    raise CommandError('Not a configured form ID: %s' % ', '.join(unknown))

            since = None
            if options['since']:
                since = datetime.datetime.fromisoformat(
                    options['since'].replace('Z', '+00:00'))

            results = sync_all(client, form_ids=form_ids, since=since, full=options['full'])

        for result in results:
            style = self.style.SUCCESS if result.ok else self.style.ERROR
            self.stdout.write(style(str(result)))

        failures = [r for r in results if not r.ok]
        if failures:
            # Exit non-zero so cron surfaces it. The successful rows are already saved.
            raise CommandError('%d of %d forms had errors; see the log.'
                               % (len(failures), len(results)))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest registration/tests/test_sync_command.py`
Expected: 6 passed.

- [ ] **Step 5: Commit**

```bash
git add registration/management/commands/sync_responses.py registration/tests/test_sync_command.py
git commit -m "feat: add sync_responses management command"
```

---

### Task 9: Protected proof file download

**Files:**
- Create: `registration/views.py`, `registration/urls.py`
- Modify: `orgreg/urls.py`
- Test: `registration/tests/test_proof_view.py`

**Interfaces:**
- Consumes: `Registration` (Task 2), the proof entry shape.
- Produces: URL name `proof_file`, pattern `proof/<int:pk>/<int:index>`, resolving to `registration.views.proof_file`, which requires an active staff session.

- [ ] **Step 1: Write the failing test**

`registration/tests/test_proof_view.py`:

```python
import pytest
from django.contrib.auth.models import Group, User
from django.urls import reverse
from django.utils import timezone

from registration.models import REVIEWERS_GROUP, Registration


@pytest.fixture
def registration_with_proof(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    (tmp_path / 'proof').mkdir()
    (tmp_path / 'proof' / 'abc.jpg').write_bytes(b'JPEGDATA')
    return Registration.objects.create(
        form_id='form-new', response_id='r1', submitted_at=timezone.now(),
        kind=Registration.Kind.NEW, raw_response={},
        proof_files=[{'file_id': 'drive-1', 'name': 'cccd.jpg', 'path': 'proof/abc.jpg'}],
    )


def proof_url(registration, index=0):
    return reverse('proof_file', args=(registration.pk, index))


@pytest.mark.django_db
def test_a_reviewer_can_read_a_proof_file(client, registration_with_proof):
    reviewer = User.objects.create_user('rev', password='pw', is_staff=True)
    reviewer.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
    client.force_login(reviewer)

    response = client.get(proof_url(registration_with_proof))

    assert response.status_code == 200
    assert b''.join(response.streaming_content) == b'JPEGDATA'


@pytest.mark.django_db
def test_an_anonymous_request_is_refused(client, registration_with_proof):
    response = client.get(proof_url(registration_with_proof))
    assert response.status_code in (302, 403)
    assert b'JPEGDATA' not in response.content


@pytest.mark.django_db
def test_a_signed_in_non_staff_user_is_refused(client, registration_with_proof):
    client.force_login(User.objects.create_user('nobody', password='pw'))

    response = client.get(proof_url(registration_with_proof))

    assert response.status_code in (302, 403)


@pytest.mark.django_db
def test_an_index_out_of_range_is_a_404(admin_client, registration_with_proof):
    assert admin_client.get(proof_url(registration_with_proof, 9)).status_code == 404


@pytest.mark.django_db
def test_an_entry_that_was_never_downloaded_is_a_404(admin_client, registration_with_proof):
    registration_with_proof.proof_files = [
        {'file_id': 'drive-1', 'name': 'cccd.jpg',
         'url': 'https://drive.google.com/file/d/drive-1/view', 'error': 'boom'}]
    registration_with_proof.save()

    assert admin_client.get(proof_url(registration_with_proof)).status_code == 404


@pytest.mark.django_db
def test_a_path_outside_the_proof_directory_is_refused(admin_client, registration_with_proof):
    registration_with_proof.proof_files = [
        {'file_id': 'x', 'name': 'x', 'path': '../../etc/passwd'}]
    registration_with_proof.save()

    assert admin_client.get(proof_url(registration_with_proof)).status_code == 404
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest registration/tests/test_proof_view.py`
Expected: FAIL with `NoReverseMatch: Reverse for 'proof_file' not found`.

- [ ] **Step 3: Write the view**

`registration/views.py`:

```python
"""Proof uploads are identity documents.

They are stored outside anything the web server serves, and this view is the
only way to read one. A UUID filename is obscurity, not access control, which
is why the check here is a staff session rather than an unguessable URL.
"""

import mimetypes
import os

from django.contrib.admin.views.decorators import staff_member_required
from django.conf import settings
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404

from registration.models import Registration


@staff_member_required
def proof_file(request, pk, index):
    registration = get_object_or_404(Registration, pk=pk)

    try:
        entry = registration.proof_files[index]
    except (IndexError, KeyError, TypeError):
        raise Http404('No such proof file.')

    relative = entry.get('path')
    if not relative:
        # The download failed; the admin page shows the Drive link instead.
        raise Http404('This proof file was never downloaded.')

    root = os.path.realpath(os.path.join(settings.MEDIA_ROOT, settings.PROOF_DIR))
    absolute = os.path.realpath(os.path.join(settings.MEDIA_ROOT, relative))
    if not absolute.startswith(root + os.sep) or not os.path.exists(absolute):
        raise Http404('No such proof file.')

    content_type, _encoding = mimetypes.guess_type(entry.get('name', absolute))
    response = FileResponse(open(absolute, 'rb'),
                            content_type=content_type or 'application/octet-stream')
    response['Content-Disposition'] = 'inline; filename="%s"' % entry.get('name', 'proof')
    return response
```

- [ ] **Step 4: Wire the URLs**

`registration/urls.py`:

```python
from django.urls import path

from registration import views

urlpatterns = [
    path('proof/<int:pk>/<int:index>', views.proof_file, name='proof_file'),
]
```

`orgreg/urls.py`:

```python
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('registration.urls')),
]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/bin/pytest registration/tests/test_proof_view.py`
Expected: 6 passed.

- [ ] **Step 6: Commit**

```bash
git add registration/views.py registration/urls.py orgreg/urls.py registration/tests/test_proof_view.py
git commit -m "feat: serve proof files only to signed-in staff"
```

---

### Task 10: The review queue

**Files:**
- Modify: `registration/admin.py`
- Test: `registration/tests/test_registration_admin.py`

**Interfaces:**
- Consumes: `Registration` (Task 2), `proof_file` URL name (Task 9).
- Produces: `RegistrationAdmin` registered for `Registration`, with `proof_links(obj) -> SafeString` used on the detail page.

- [ ] **Step 1: Write the failing test**

`registration/tests/test_registration_admin.py`:

```python
import pytest
from django.contrib.auth.models import Group, User
from django.utils import timezone

from registration.models import REVIEWERS_GROUP, Registration


@pytest.fixture
def reviewer_client(client, db):
    reviewer = User.objects.create_user('rev', password='pw', is_staff=True)
    reviewer.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
    client.force_login(reviewer)
    client.reviewer = reviewer
    return client


@pytest.fixture
def pending():
    return Registration.objects.create(
        form_id='form-new', response_id='r1', submitted_at=timezone.now(),
        kind=Registration.Kind.NEW, raw_response={},
        applicant_name='Nguyen Van A', email='a@example.com',
        vnoj_username='truc', workplace='THPT Chuyen Alpha',
        organization_type=Registration.OrganizationType.SCHOOL,
        proof_files=[{'file_id': 'd1', 'name': 'cccd.jpg', 'path': 'proof/abc.jpg'}],
    )


@pytest.mark.django_db
def test_a_reviewer_can_open_the_list(reviewer_client, pending):
    response = reviewer_client.get('/admin/registration/registration/')

    assert response.status_code == 200
    assert b'truc' in response.content
    assert b'THPT Chuyen Alpha' in response.content


@pytest.mark.django_db
def test_a_reviewer_can_open_the_detail_page(reviewer_client, pending):
    response = reviewer_client.get('/admin/registration/registration/%d/change/' % pending.pk)

    assert response.status_code == 200
    assert b'cccd.jpg' in response.content


@pytest.mark.django_db
def test_google_sourced_fields_are_read_only(reviewer_client, pending):
    response = reviewer_client.get('/admin/registration/registration/%d/change/' % pending.pk)
    content = response.content.decode()

    # Everything the applicant submitted is a record, not an editable field.
    assert 'name="applicant_name"' not in content
    assert 'name="vnoj_username"' not in content
    assert 'name="organization_type"' not in content
    # The reviewer's own two fields stay writable.
    assert 'name="review_note"' in content
    assert 'name="name"' in content


@pytest.mark.django_db
def test_a_reviewer_cannot_add_a_registration(reviewer_client):
    assert reviewer_client.get('/admin/registration/registration/add/').status_code == 403


@pytest.mark.django_db
def test_a_reviewer_cannot_delete_a_registration(reviewer_client, pending):
    response = reviewer_client.post(
        '/admin/registration/registration/%d/delete/' % pending.pk, {'post': 'yes'})

    assert response.status_code == 403
    assert Registration.objects.filter(pk=pending.pk).exists()


@pytest.mark.django_db
def test_a_superuser_can_delete_a_registration(admin_client, pending):
    admin_client.post('/admin/registration/registration/%d/delete/' % pending.pk,
                      {'post': 'yes'})

    assert not Registration.objects.filter(pk=pending.pk).exists()


@pytest.mark.django_db
def test_the_proof_link_points_at_the_protected_view(reviewer_client, pending):
    response = reviewer_client.get('/admin/registration/registration/%d/change/' % pending.pk)

    assert ('/proof/%d/0' % pending.pk).encode() in response.content


@pytest.mark.django_db
def test_a_failed_proof_download_shows_the_drive_link(reviewer_client, pending):
    pending.proof_files = [{'file_id': 'd1', 'name': 'cccd.jpg',
                            'url': 'https://drive.google.com/file/d/d1/view',
                            'error': 'boom'}]
    pending.save()

    response = reviewer_client.get('/admin/registration/registration/%d/change/' % pending.pk)

    assert b'drive.google.com/file/d/d1/view' in response.content


@pytest.mark.django_db
def test_the_list_can_be_filtered_by_state(reviewer_client, pending):
    response = reviewer_client.get('/admin/registration/registration/?state__exact=pending')

    assert response.status_code == 200
    assert b'truc' in response.content


@pytest.mark.django_db
def test_the_list_can_be_searched_by_email(reviewer_client, pending):
    assert b'truc' in reviewer_client.get(
        '/admin/registration/registration/?q=a@example.com').content
    assert b'truc' not in reviewer_client.get(
        '/admin/registration/registration/?q=nobody@example.com').content


@pytest.mark.django_db
def test_the_list_can_be_searched_by_vnoj_account(reviewer_client, pending):
    # The judge account is how a reviewer finds an applicant they were asked about.
    assert b'THPT Chuyen Alpha' in reviewer_client.get(
        '/admin/registration/registration/?q=truc').content
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest registration/tests/test_registration_admin.py`
Expected: FAIL — 404, because `Registration` is not registered in the admin.

- [ ] **Step 3: Write the admin**

Append to `registration/admin.py`:

```python
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

from registration.models import Registration

# Everything Google supplied. `name` is deliberately NOT here: since Task 14 it
# is a reviewer-entered note recording which organization they created in the
# judge, so it must stay editable.
GOOGLE_FIELDS = (
    'form_id', 'response_id', 'submitted_at', 'kind', 'about', 'reason',
    'organization_name', 'applicant_name', 'facebook', 'email', 'vnoj_username',
    'workplace', 'organization_type', 'codeforces', 'commitment', 'raw_response',
)


@admin.register(Registration)
class RegistrationAdmin(admin.ModelAdmin):
    """The review queue. Everything Google supplied is read-only: a reviewer
    records a decision, they do not edit what somebody submitted."""

    list_display = ('submitted_at', 'applicant_name', 'vnoj_username', 'workplace',
                    'organization_type', 'state', 'reviewer')
    list_filter = ('state', 'organization_type', 'kind', 'submitted_at')
    search_fields = ('applicant_name', 'email', 'vnoj_username', 'workplace',
                     'organization_name', 'name')
    date_hierarchy = 'submitted_at'
    ordering = ('-submitted_at',)
    list_select_related = ('reviewer',)

    readonly_fields = GOOGLE_FIELDS + ('proof_links', 'state', 'reviewer', 'reviewed_at')
    fieldsets = (
        (_('Applicant'), {'fields': ('applicant_name', 'email', 'facebook',
                                     'vnoj_username', 'codeforces')}),
        (_('Application'), {'fields': ('kind', 'organization_type', 'workplace',
                                       'organization_name', 'about', 'reason',
                                       'commitment')}),
        (_('Proof'), {'fields': ('proof_links',)}),
        # `name` and `review_note` are the only writable fields: the decision, and
        # a record of which organization was created in the judge for it.
        (_('Review'), {'fields': ('state', 'reviewer', 'reviewed_at', 'name',
                                  'review_note')}),
        (_('Provenance'), {'classes': ('collapse',),
                           'fields': ('form_id', 'response_id', 'submitted_at',
                                      'raw_response')}),
    )

    @admin.display(description=_('proof files'))
    def proof_links(self, obj):
        if not obj.proof_files:
            return _('No files were uploaded.')

        rows = []
        for index, entry in enumerate(obj.proof_files):
            name = entry.get('name', entry.get('file_id', '?'))
            if entry.get('path'):
                rows.append(format_html(
                    '<a href="{}" target="_blank" rel="noopener">{}</a>',
                    reverse('proof_file', args=(obj.pk, index)), name))
            else:
                # The download failed. Offer the Drive link so review is not blocked.
                rows.append(format_html(
                    '<a href="{}" target="_blank" rel="noopener">{}</a> '
                    '<span style="color:#b00">({})</span>',
                    entry.get('url', ''), name, entry.get('error', 'not downloaded')))
        return mark_safe('<br>'.join(rows))

    def has_add_permission(self, request):
        # Rows come from Google only.
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest registration/tests/test_registration_admin.py`
Expected: 10 passed.

- [ ] **Step 5: Commit**

```bash
git add registration/admin.py registration/tests/test_registration_admin.py
git commit -m "feat: add the registration review queue to the admin"
```

---

### Task 11: Approve and reject

**Files:**
- Modify: `registration/admin.py`
- Create: `templates/admin/registration/registration/reject_confirmation.html`
- Test: `registration/tests/test_review_actions.py`

**Interfaces:**
- Consumes: `Registration.approve`/`reject` (Task 2), `RegistrationAdmin` (Task 10).
- Produces: admin actions `approve_registrations` and `reject_registrations`, and `registration.admin.RejectForm` with a required `review_note` field.

- [ ] **Step 1: Write the failing test**

`registration/tests/test_review_actions.py`:

```python
import pytest
from django.contrib.auth.models import Group, User
from django.utils import timezone

from registration.models import REVIEWERS_GROUP, Registration

URL = '/admin/registration/registration/'


@pytest.fixture
def reviewer_client(client, db):
    reviewer = User.objects.create_user('rev', password='pw', is_staff=True)
    reviewer.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
    client.force_login(reviewer)
    client.reviewer = reviewer
    return client


def make(response_id, state=Registration.State.PENDING):
    return Registration.objects.create(
        form_id='form-new', response_id=response_id, submitted_at=timezone.now(),
        kind=Registration.Kind.NEW, raw_response={}, name='Alpha', state=state)


@pytest.mark.django_db
def test_approve_marks_the_rows_and_records_the_reviewer(reviewer_client):
    first, second = make('r1'), make('r2')

    reviewer_client.post(URL, {'action': 'approve_registrations',
                               '_selected_action': [first.pk, second.pk]}, follow=True)

    first.refresh_from_db()
    assert first.state == Registration.State.APPROVED
    assert first.reviewer == reviewer_client.reviewer
    assert first.reviewed_at is not None
    second.refresh_from_db()
    assert second.state == Registration.State.APPROVED


@pytest.mark.django_db
def test_approve_leaves_an_already_reviewed_row_alone(reviewer_client):
    other = User.objects.create_user('other')
    done = make('r1')
    done.reject(other, 'no')

    reviewer_client.post(URL, {'action': 'approve_registrations',
                               '_selected_action': [done.pk]}, follow=True)

    done.refresh_from_db()
    assert done.state == Registration.State.REJECTED
    assert done.reviewer == other


@pytest.mark.django_db
def test_reject_first_shows_a_confirmation_page_asking_for_a_note(reviewer_client):
    target = make('r1')

    response = reviewer_client.post(URL, {'action': 'reject_registrations',
                                          '_selected_action': [target.pk]})

    assert response.status_code == 200
    assert b'review_note' in response.content
    target.refresh_from_db()
    assert target.state == Registration.State.PENDING


@pytest.mark.django_db
def test_reject_applies_the_note_once_confirmed(reviewer_client):
    target = make('r1')

    reviewer_client.post(URL, {'action': 'reject_registrations',
                               '_selected_action': [target.pk],
                               'confirmed': '1',
                               'review_note': 'proof unreadable'}, follow=True)

    target.refresh_from_db()
    assert target.state == Registration.State.REJECTED
    assert target.review_note == 'proof unreadable'
    assert target.reviewer == reviewer_client.reviewer


@pytest.mark.django_db
def test_reject_refuses_an_empty_note(reviewer_client):
    target = make('r1')

    response = reviewer_client.post(URL, {'action': 'reject_registrations',
                                          '_selected_action': [target.pk],
                                          'confirmed': '1', 'review_note': ''})

    assert response.status_code == 200
    target.refresh_from_db()
    assert target.state == Registration.State.PENDING


@pytest.mark.django_db
def test_approve_stores_an_empty_note(reviewer_client):
    target = make('r1')

    reviewer_client.post(URL, {'action': 'approve_registrations',
                               '_selected_action': [target.pk]}, follow=True)

    target.refresh_from_db()
    assert target.review_note == ''
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest registration/tests/test_review_actions.py`
Expected: FAIL — the actions are not registered, so the rows stay pending.

- [ ] **Step 3: Add the reject form and the actions**

Append to `registration/admin.py`:

```python
from django import forms
from django.contrib import messages
from django.contrib.admin import helpers
from django.template.response import TemplateResponse


class RejectForm(forms.Form):
    """A rejection without a reason is useless to whoever has to act on it."""

    review_note = forms.CharField(
        label=_('Reason for rejection'), widget=forms.Textarea(attrs={'rows': 4}),
        required=True,
        help_text=_('Recorded on the registration. Say what was wrong with it.'),
    )
```

Then add to `RegistrationAdmin`:

```python
    actions = ('approve_registrations', 'reject_registrations')

    @admin.action(description=_('Approve the selected registrations'))
    def approve_registrations(self, request, queryset):
        approved = sum(1 for r in queryset if r.approve(request.user))
        skipped = queryset.count() - approved

        self.message_user(request, _('Approved %d registration(s).') % approved,
                          messages.SUCCESS)
        if skipped:
            self.message_user(
                request,
                _('Left %d alone because they had already been reviewed.') % skipped,
                messages.WARNING)

    @admin.action(description=_('Reject the selected registrations'))
    def reject_registrations(self, request, queryset):
        if request.POST.get('confirmed'):
            form = RejectForm(request.POST)
            if form.is_valid():
                note = form.cleaned_data['review_note']
                rejected = sum(1 for r in queryset if r.reject(request.user, note))
                skipped = queryset.count() - rejected

                self.message_user(request, _('Rejected %d registration(s).') % rejected,
                                  messages.SUCCESS)
                if skipped:
                    self.message_user(
                        request,
                        _('Left %d alone because they had already been reviewed.') % skipped,
                        messages.WARNING)
                return None
        else:
            form = RejectForm()

        return TemplateResponse(
            request, 'admin/registration/registration/reject_confirmation.html', {
                **self.admin_site.each_context(request),
                'title': _('Reject registrations'),
                'queryset': queryset,
                'form': form,
                'action_checkbox_name': helpers.ACTION_CHECKBOX_NAME,
            })
```

- [ ] **Step 4: Write the confirmation template**

`templates/admin/registration/registration/reject_confirmation.html`:

```html
{% extends "admin/base_site.html" %}
{% load i18n %}

{% block content %}
  <p>{% blocktrans count counter=queryset|length %}Reject this registration?{% plural %}Reject these {{ counter }} registrations?{% endblocktrans %}</p>

  <ul>
    {% for registration in queryset %}
      <li>{{ registration }} — {{ registration.get_state_display }}</li>
    {% endfor %}
  </ul>

  <form method="post">
    {% csrf_token %}
    {{ form.as_p }}
    {% for registration in queryset %}
      <input type="hidden" name="{{ action_checkbox_name }}" value="{{ registration.pk }}">
    {% endfor %}
    <input type="hidden" name="action" value="reject_registrations">
    <input type="hidden" name="confirmed" value="1">
    <input type="submit" value="{% trans 'Reject' %}">
    <a href="{% url 'admin:registration_registration_changelist' %}">{% trans 'Cancel' %}</a>
  </form>
{% endblock %}
```

The `TEMPLATES` `DIRS` entry from Task 1 already includes `BASE_DIR / 'templates'`, so no settings change is needed.

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/bin/pytest registration/tests/test_review_actions.py`
Expected: 6 passed.

Run the whole suite: `.venv/bin/pytest`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add registration/admin.py templates registration/tests/test_review_actions.py
git commit -m "feat: add approve and reject review actions"
```

---

### Task 12: Admin branding and the sync cursor view

**Files:**
- Modify: `registration/admin.py`
- Test: `registration/tests/test_admin_site.py`

**Interfaces:**
- Consumes: `SyncCursor` (Task 2), `RegistrationAdmin` (Task 10).
- Produces: `SyncCursorAdmin`, read-only, superuser-only; admin site titles set.

- [ ] **Step 1: Write the failing test**

`registration/tests/test_admin_site.py`:

```python
import pytest
from django.contrib.auth.models import Group, User

from registration.models import REVIEWERS_GROUP, SyncCursor


@pytest.mark.django_db
def test_the_admin_index_is_branded(admin_client):
    assert b'Organization registrations' in admin_client.get('/admin/').content


@pytest.mark.django_db
def test_a_superuser_can_see_the_sync_cursors(admin_client):
    SyncCursor.objects.create(form_id='form-new')
    assert admin_client.get('/admin/registration/synccursor/').status_code == 200


@pytest.mark.django_db
def test_a_reviewer_cannot_see_the_sync_cursors(client):
    reviewer = User.objects.create_user('rev', password='pw', is_staff=True)
    reviewer.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
    client.force_login(reviewer)

    assert client.get('/admin/registration/synccursor/').status_code == 403


@pytest.mark.django_db
def test_sync_cursors_cannot_be_edited_by_hand(admin_client):
    SyncCursor.objects.create(form_id='form-new')

    assert admin_client.get('/admin/registration/synccursor/add/').status_code == 403
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest registration/tests/test_admin_site.py`
Expected: FAIL — 404 for the sync cursor pages.

- [ ] **Step 3: Register the cursor admin and brand the site**

Append to `registration/admin.py`:

```python
from registration.models import SyncCursor

admin.site.site_header = _('Organization registrations')
admin.site.site_title = _('Organization registrations')
admin.site.index_title = _('Review queue')


@admin.register(SyncCursor)
class SyncCursorAdmin(admin.ModelAdmin):
    """Visible so an operator can see whether the sync is healthy. Read-only:
    editing a watermark by hand is a way to lose responses, not a feature."""

    list_display = ('form_id', 'last_synced_at', 'last_run_at', 'has_error')
    readonly_fields = ('form_id', 'last_synced_at', 'last_run_at', 'last_error')

    @admin.display(boolean=True, description=_('errored'))
    def has_error(self, obj):
        return bool(obj.last_error)

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest registration/tests/test_admin_site.py`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add registration/admin.py registration/tests/test_admin_site.py
git commit -m "feat: expose sync cursors read-only and brand the admin"
```

---

### Task 13: Documentation and operational wiring

**Files:**
- Create: `README.md`
- Create: `docs/operations.md`
- Modify: `.gitignore`
- Test: manual verification, described below.

**Interfaces:**
- Consumes: every task above.
- Produces: no code interfaces. This task makes the service runnable by somebody who did not build it.

- [ ] **Step 1: Confirm the whole suite passes**

Run: `.venv/bin/pytest`
Expected: all tests pass. Record the count.

- [ ] **Step 2: Confirm a clean install works end to end**

Run:

```bash
rm -f db.sqlite3
SUPERADMIN_PASSWORD=a-long-enough-password .venv/bin/python manage.py migrate
SUPERADMIN_PASSWORD=a-long-enough-password .venv/bin/python manage.py create_admin
.venv/bin/python manage.py check --deploy
```

Expected: migrations apply, the super administrator is created, and `check --deploy` reports only warnings that are expected in development (`SECURE_*`, `DEBUG`).

- [ ] **Step 3: Write `README.md`**

```markdown
# Organization registration review service

Applicants fill in a Google Form. This service mirrors those responses into a
local database every five minutes and gives staff a queue to approve or reject
them.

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
cp .env.example .env          # then fill it in
set -a && . ./.env && set +a
.venv/bin/python manage.py migrate
.venv/bin/python manage.py create_admin
.venv/bin/python manage.py runserver
```

The admin is at http://localhost:8000/admin/.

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

`registration/forms_map.py` ships with its question IDs commented out, because
they do not exist until the Google Forms are built. Fill them in, or every
response will import with empty fields. `docs/operations.md` explains how to
read the IDs out of a form.
```

- [ ] **Step 4: Write `docs/operations.md`**

```markdown
# Operations

## Google credentials

**Getting them from scratch: see `docs/google-setup.md`** — that guide walks
through creating the service account, sharing both forms and the Drive upload
folder with it, and reading the two form IDs out of the editor URLs. Read it
first; this section is the summary.

The shipped `build_client()` loads a service account key file only. The normal
path is to share each form with the service account's email as Editor. Pick one
of these only if your Workspace forbids that sharing (each needs a code change):

1. **Domain-wide delegation** — a Workspace administrator authorises the service
   account's client ID for `forms.responses.readonly` and `drive.readonly`.
   Preferred: nothing to refresh.
2. **One-time OAuth consent** as the form owner, storing the refresh token at
   `GOOGLE_CREDENTIALS_FILE`.

Point `GOOGLE_CREDENTIALS_FILE` at the resulting JSON.

## Filling in the question maps

Question IDs are opaque and are not visible in the Google Forms editor. Read
them from the API:

```bash
curl -H "Authorization: Bearer $(gcloud auth print-access-token)" \
  https://forms.googleapis.com/v1/forms/<formId> | python3 -m json.tool
```

Each entry under `items[]` has a `title` and a
`questionItem.question.questionId`. Put those IDs into `registration/forms_map.py`
against the matching `Registration` field name, and commit the change.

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
```

- [ ] **Step 5: Extend `.gitignore`**

Append:

```
staticfiles/
.env
```

- [ ] **Step 6: Verify the documented quickstart actually works**

Follow `README.md` from a clean checkout in a temporary directory, with a dummy
`.env`. Confirm `manage.py runserver` starts and `/admin/` renders the login
page. Fix any step in the README that did not work as written.

- [ ] **Step 7: Commit**

```bash
git add README.md docs/operations.md .gitignore
git commit -m "docs: add README and operations guide"
```

---

## Notes for the implementer

**The two rules that explain most of the code.** A submission must never be
lost, and a decision must never be silently undone. Every `try`/`except` in
`sync.py` exists for the first; the `is_pending` guard in `import_response` and
in `Registration._review` exists for the second. If a change seems to require
weakening either, stop and raise it rather than working around it.

**Do not add validation on import.** It will look like an omission that
`Registration` accepts blank everything. It is deliberate, and section 6 of the
spec explains why: this service cannot see the judge's data, so any rule it
enforced would be a guess, and a wrong guess would discard a real submission.

**Where this plan departs from the spec's file layout.** Section 12 of the
spec sketches `sync.py` as holding "mapping and import". This plan splits the
mapping into `registration/mapping.py`, because it is a pure function over
dictionaries that imports nothing from Django and is worth testing without a
database. The plan also adds four files the spec's sketch does not mention:
`registration/urls.py`, `registration/tests/fakes.py`,
`registration/tests/conftest.py`, and the `templates/` directory for the reject
confirmation page. None of this changes behaviour.

**Blocked before Task 6?** The Google credential path (spec section 10) is the
one thing that can stop this work. Tasks 1 through 5 and 9 through 13 need no
credential at all, and Tasks 6 through 8 are tested entirely against
`FakeGoogleClient`. Only the final manual verification needs real access, so a
credential that is still being arranged should not stall the build.

---

### Task 14: Reshape Registration to the real Google Form

**Runs before Task 10.** Task 10's admin displays these columns, so the model
must match the form first. Added 2026-09-22, after reading the live form.

**Why:** the model was designed from the judge's old form. The real Google Form
("Register", `1rSsiuIIDN0bBH6gfYXFU85XJ6ZDokg3ORecA39Evjos`) collects a different
set of facts. Mapping as-is would leave the queue's organization column blank on
every row and would drop the single most important field — the applicant's VNOJ
account, which is how a reviewer knows whose account to promote after approving.

**Files:**
- Modify: `registration/models.py`
- Create: `registration/migrations/0004_reshape_registration.py` (generated)
- Modify: `registration/forms_map.py`
- Test: `registration/tests/test_models.py`, `registration/tests/test_mapping.py`

**Interfaces:**
- Consumes: `Registration` (Task 2), `map_response` (Task 5).
- Produces: `Registration` gains `vnoj_username`, `workplace`, `organization_type`,
  `codeforces`, `commitment`; loses `slug`, `short_name`, `phone`.
  `Registration.OrganizationType` with `PERSONAL = 'personal'` and `SCHOOL = 'school'`.
  `NEW_ORG_MAP` fully populated.

**The live form, read from the API on 2026-09-22:**

| Question ID | Req | Type | Title | Maps to |
|---|---|---|---|---|
| `6e1bb7d5` | yes | text | Email | `email` |
| `22b2ddec` | yes | text | Tên của bạn | `applicant_name` |
| `741b8004` | yes | text | Tài khoản VNOJ | `vnoj_username` |
| `2123bb4f` | yes | text | Nơi đang học / đang công tác | `workplace` |
| `41b3d04d` | yes | radio | Loại tổ chức bạn muốn đăng ký | `organization_type` |
| `065d57d2` | yes | file | Minh chứng xác thực giáo viên | `proof_files` |
| `217c9dd9` | no | text | Đôi nét về việc dạy của bạn | `about` |
| `72243612` | no | text | Account Codeforces | `codeforces` |
| `3b11ffaf` | yes | text | Tài khoản Facebook | `facebook` |
| `537aeb9e` | no | text | Ghi chú khác | `reason` |
| `074893dc` | yes | text | Cam kết không lạm dụng | `commitment` |
| `3d711956` | yes | checkbox | Nhắn tin page VNOI xác nhận | *(unmapped — a confirmation tick carrying no information; stays in `raw_response`)* |

The radio's two options are the literal strings `Tổ chức cá nhân` and
`Tổ chức trường học`. The file question is `maxFiles=1`, `maxFileSize=10485760`,
`types=['ANY']` — applicants may upload any file type, which is why the proof
view's content-type allowlist exists.

**Fields removed:** `slug`, `short_name`, `phone`. The form never collects them.
A slug and short name are chosen when the organization is actually created in the
judge, by the person creating it.

**`name` is kept but changes meaning.** It is no longer form-sourced. It becomes a
reviewer-editable note recording the organization name created in the judge, so
the manual follow-up step leaves a trace. It must therefore be writable in the
admin alongside `review_note`, not read-only with the Google fields.

- [ ] **Step 1: Write the failing model test**

Add to `registration/tests/test_models.py`:

```python
@pytest.mark.django_db
def test_registration_carries_the_fields_the_real_form_collects():
    registration = make_registration(
        vnoj_username='truc', workplace='THPT Chuyen',
        organization_type=Registration.OrganizationType.SCHOOL,
        codeforces='tourist', commitment='Co',
    )

    registration.refresh_from_db()
    assert registration.vnoj_username == 'truc'
    assert registration.workplace == 'THPT Chuyen'
    assert registration.organization_type == 'school'
    assert registration.codeforces == 'tourist'
    assert registration.commitment == 'Co'


@pytest.mark.django_db
def test_fields_the_form_never_collects_are_gone():
    names = {f.name for f in Registration._meta.get_fields()}
    assert {'slug', 'short_name', 'phone'}.isdisjoint(names)
```

- [ ] **Step 2: Run it and watch it fail**

Run: `.venv/bin/pytest registration/tests/test_models.py -v`
Expected: FAIL — `TypeError` on the unexpected keyword arguments.

- [ ] **Step 3: Change the model**

In `registration/models.py`, inside `Registration`, add alongside `Kind`:

```python
    class OrganizationType(models.TextChoices):
        PERSONAL = 'personal', _('Personal organization')
        SCHOOL = 'school', _('School organization')
```

Delete the `slug`, `short_name` and `phone` fields. Add, beside the other
form-sourced fields and equally `blank=True`:

```python
    vnoj_username = models.CharField(_('VNOJ account'), max_length=150, blank=True,
                                     help_text=_('The judge account to make an '
                                                 'organization admin on approval.'))
    workplace = models.CharField(_('school or workplace'), max_length=256, blank=True)
    organization_type = models.CharField(_('organization type'), max_length=8, blank=True,
                                         choices=OrganizationType.choices)
    codeforces = models.CharField(_('Codeforces handle'), max_length=64, blank=True)
    commitment = models.TextField(_('commitment'), blank=True)
```

Change `name`'s definition and comment so it reads as reviewer-entered, not
form-sourced:

```python
    # Not from the form: the reviewer records here which organization they
    # created in the judge, so the manual follow-up leaves a trace.
    name = models.CharField(_('organization created'), max_length=128, blank=True)
```

`organization_label` still returns `name` for a `NEW` row; leave it.

- [ ] **Step 4: Generate the migration**

Run: `.venv/bin/python manage.py makemigrations registration -n reshape_registration`
Expected: `0004_reshape_registration.py`, removing three fields and adding five.

- [ ] **Step 5: Run the model tests**

Run: `.venv/bin/pytest registration/tests/test_models.py -v`
Expected: all pass.

- [ ] **Step 6: Fill in the question map**

Replace the commented placeholder in `registration/forms_map.py`:

```python
# Form "Register" — 1rSsiuIIDN0bBH6gfYXFU85XJ6ZDokg3ORecA39Evjos
# Read from the Forms API on 2026-09-22. Editing a question in the form can
# change its ID; an unmapped ID is warned about on every sync and its answer is
# kept in Registration.raw_response, so drift is repairable by backfill.
NEW_ORG_MAP = {
    '6e1bb7d5': 'email',
    '22b2ddec': 'applicant_name',
    '741b8004': 'vnoj_username',
    '2123bb4f': 'workplace',
    '41b3d04d': 'organization_type',
    '065d57d2': 'proof_files',
    '217c9dd9': 'about',
    '72243612': 'codeforces',
    '3b11ffaf': 'facebook',
    '537aeb9e': 'reason',
    '074893dc': 'commitment',
    # '3d711956' is the "message the VNOI page" confirmation tick. It carries no
    # information, so it is deliberately unmapped and lives in raw_response.
}
```

Leave `KYC_MAP` empty and commented: that form does not exist yet.

- [ ] **Step 7: Test the radio answer maps to a stored choice**

The radio sends the Vietnamese label, not the choice value. Add to
`registration/tests/test_mapping.py`:

```python
def test_the_organization_type_radio_maps_to_a_stored_choice():
    config = {'kind': 'new', 'map': {'41b3d04d': 'organization_type'}}
    response = {
        'responseId': 'r1', 'createTime': '2026-09-20T03:00:00Z',
        'answers': {'41b3d04d': {'questionId': '41b3d04d', 'textAnswers': {
            'answers': [{'value': 'Tổ chức trường học'}]}}},
    }

    mapped = map_response(response, 'form-new', config)

    assert mapped.fields['organization_type'] == 'school'
```

- [ ] **Step 8: Translate the radio label in the mapper**

`map_response` currently stores the raw string, which would not match the
`OrganizationType` choices. In `registration/mapping.py`, add a translation table
and apply it after joining the text answers:

```python
# The radio sends its visible Vietnamese label; the model stores a choice value.
# An unrecognised label is stored verbatim rather than dropped, so a renamed
# option shows up in the queue instead of vanishing.
CHOICE_VALUES = {
    'organization_type': {
        'Tổ chức cá nhân': 'personal',
        'Tổ chức trường học': 'school',
    },
}
```

and, where `fields[field]` is assigned:

```python
value = ', '.join(v for v in values if v)
fields[field] = CHOICE_VALUES.get(field, {}).get(value, value)
```

- [ ] **Step 9: Run everything**

Run: `.venv/bin/pytest`
Expected: all pass.
Run: `.venv/bin/python manage.py makemigrations --check --dry-run`
Expected: no changes outstanding.

- [ ] **Step 10: Commit**

```bash
git add registration/models.py registration/migrations registration/forms_map.py \
        registration/tests/test_models.py registration/tests/test_mapping.py
git commit -m "feat: reshape Registration to the fields the real form collects"
```

**Knock-on for Task 10:** its `list_display`, `search_fields` and `fieldsets`
reference `slug` and `short_name`, which no longer exist. When Task 10 runs, use
`vnoj_username`, `workplace` and `organization_type` in the list instead, search
on `applicant_name`, `email`, `vnoj_username` and `workplace`, and keep `name`
out of the read-only set so a reviewer can fill it in.

---

### Task 15: Pull new submissions when the queue is opened

Added 2026-09-22 at the owner's request, after they submitted a test response and
found nothing appeared: on a laptop there is no cron, so nothing polls.

**Goal:** opening the review queue pulls new responses, throttled so that
filtering, searching and paging do not each wait on a Google round trip; plus an
explicit button that syncs regardless of the throttle.

**Files:**
- Modify: `registration/admin.py`, `orgreg/settings.py`, `.env.example`
- Create: `templates/admin/registration/registration/change_list.html`
- Test: `registration/tests/test_admin_autosync.py`

**Interfaces:**
- Consumes: `sync_all` (Task 7), `build_client` (Task 6), `SyncCursor` (Task 2).
- Produces: `settings.ADMIN_AUTOSYNC_SECONDS: int`; admin URL name
  `admin:registration_registration_sync_now`.

**The throttle needs no new state.** `SyncCursor.last_run_at` is already written
on every sync. The newest value across cursors is when anything last ran, so a
manual `manage.py sync_responses` also suppresses the next auto-pull, which is
the behaviour you want.

**The rule this task must not break:** a Google failure must never break the
queue page. Reviewers have to be able to work on what already arrived even when
Google is unreachable. Every sync path here is wrapped so failure becomes an
admin warning, not an exception.

- [ ] **Step 1: Write the failing tests**

`registration/tests/test_admin_autosync.py`:

```python
import datetime

import pytest
from django.contrib import messages
from django.contrib.auth.models import Group, User
from django.contrib.messages import get_messages
from django.utils import timezone

from registration.models import REVIEWERS_GROUP, Registration, SyncCursor
from registration.tests.fakes import FakeGoogleClient

URL = '/admin/registration/registration/'
SYNC_NOW = '/admin/registration/registration/sync-now/'
FORMS = {'form-new': {'kind': 'new', 'map': {'q-name': 'applicant_name'}}}


def response(response_id):
    return {'responseId': response_id, 'createTime': '2026-09-20T04:00:00Z',
            'lastSubmittedTime': '2026-09-20T04:00:00Z',
            'answers': {'q-name': {'questionId': 'q-name',
                                   'textAnswers': {'answers': [{'value': 'A'}]}}}}


@pytest.fixture
def reviewer_client(client, db):
    reviewer = User.objects.create_user('rev', password='pw', is_staff=True)
    reviewer.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
    client.force_login(reviewer)
    return client


@pytest.fixture
def patched_client(monkeypatch):
    fake = FakeGoogleClient({'form-new': [response('r1')]}, {})
    monkeypatch.setattr('registration.admin.build_client', lambda: fake)
    return fake


@pytest.mark.django_db
def test_opening_the_queue_pulls_new_responses(settings, reviewer_client, patched_client):
    settings.GOOGLE_FORMS = FORMS
    settings.ADMIN_AUTOSYNC_SECONDS = 60

    reviewer_client.get(URL)

    assert Registration.objects.filter(response_id='r1').exists()


@pytest.mark.django_db
def test_a_recent_sync_suppresses_the_next_pull(settings, reviewer_client, patched_client):
    settings.GOOGLE_FORMS = FORMS
    settings.ADMIN_AUTOSYNC_SECONDS = 60
    SyncCursor.objects.create(form_id='form-new', last_run_at=timezone.now())

    reviewer_client.get(URL)

    assert patched_client.listed == []


@pytest.mark.django_db
def test_a_stale_cursor_allows_the_pull(settings, reviewer_client, patched_client):
    settings.GOOGLE_FORMS = FORMS
    settings.ADMIN_AUTOSYNC_SECONDS = 60
    SyncCursor.objects.create(
        form_id='form-new',
        last_run_at=timezone.now() - datetime.timedelta(seconds=120))

    reviewer_client.get(URL)

    assert patched_client.listed != []


@pytest.mark.django_db
def test_zero_disables_the_auto_pull(settings, reviewer_client, patched_client):
    settings.GOOGLE_FORMS = FORMS
    settings.ADMIN_AUTOSYNC_SECONDS = 0

    reviewer_client.get(URL)

    assert patched_client.listed == []


@pytest.mark.django_db
def test_google_being_unreachable_does_not_break_the_queue(
        settings, reviewer_client, monkeypatch):
    settings.GOOGLE_FORMS = FORMS
    settings.ADMIN_AUTOSYNC_SECONDS = 60

    def explode():
        raise RuntimeError('credentials are wrong')

    monkeypatch.setattr('registration.admin.build_client', explode)

    response_ = reviewer_client.get(URL, follow=True)

    # The reviewer must still be able to work on what already arrived.
    assert response_.status_code == 200
    warnings = [m for m in get_messages(response_.wsgi_request)
                if m.level == messages.WARNING]
    assert warnings, 'the failure should be reported, not swallowed'


@pytest.mark.django_db
def test_an_action_post_does_not_trigger_a_pull(settings, reviewer_client, patched_client):
    settings.GOOGLE_FORMS = FORMS
    settings.ADMIN_AUTOSYNC_SECONDS = 60

    reviewer_client.post(URL, {'action': 'approve_registrations',
                               '_selected_action': []}, follow=True)

    assert patched_client.listed == []


@pytest.mark.django_db
def test_sync_now_ignores_the_throttle(settings, reviewer_client, patched_client):
    settings.GOOGLE_FORMS = FORMS
    settings.ADMIN_AUTOSYNC_SECONDS = 60
    SyncCursor.objects.create(form_id='form-new', last_run_at=timezone.now())

    reviewer_client.get(SYNC_NOW, follow=True)

    assert patched_client.listed != []


@pytest.mark.django_db
def test_sync_now_needs_change_permission(client, db, patched_client, settings):
    settings.GOOGLE_FORMS = FORMS
    client.force_login(User.objects.create_user('nobody', password='pw'))

    assert client.get(SYNC_NOW).status_code in (302, 403)
    assert patched_client.listed == []
```

- [ ] **Step 2: Run them and watch them fail**

Run: `.venv/bin/pytest registration/tests/test_admin_autosync.py -v`
Expected: FAIL — no `sync-now/` route, no auto-pull.

- [ ] **Step 3: Add the setting**

In `orgreg/settings.py`, beside the other sync settings:

```python
# Opening the review queue pulls new responses, at most this often. Filtering,
# searching and paging all re-render the changelist, so an unthrottled pull
# would make every interaction wait on Google. 0 disables it and leaves the
# cron job as the only source.
ADMIN_AUTOSYNC_SECONDS = int(os.environ.get('ADMIN_AUTOSYNC_SECONDS', '60'))
```

Add to `.env.example`:

```
# Seconds between automatic pulls when the review queue is opened. 0 disables.
ADMIN_AUTOSYNC_SECONDS=60
```

- [ ] **Step 4: Implement it in `RegistrationAdmin`**

Imports go in the top block: `Max` from `django.db.models`, `path` from
`django.urls`, `redirect` from `django.shortcuts`, `timezone` from
`django.utils`, `PermissionDenied` from `django.core.exceptions`, plus
`build_client` from `registration.google`, `sync_all` from `registration.sync`,
and `SyncCursor` added to the existing models import. Add `import logging` and a
module-level `logger = logging.getLogger(__name__)` if not already present.

```python
    def get_urls(self):
        return [
            path('sync-now/', self.admin_site.admin_view(self.sync_now_view),
                 name='registration_registration_sync_now'),
        ] + super().get_urls()

    def changelist_view(self, request, extra_context=None):
        # Only on a plain page view: an action POST re-renders the changelist,
        # and syncing there would delay every approve and reject.
        if request.method == 'GET':
            self._autosync(request)
        return super().changelist_view(request, extra_context)

    def _autosync(self, request):
        seconds = settings.ADMIN_AUTOSYNC_SECONDS
        if not seconds or not settings.GOOGLE_FORMS:
            return
        if not self.has_change_permission(request):
            return
        newest = SyncCursor.objects.aggregate(Max('last_run_at'))['last_run_at__max']
        if newest and (timezone.now() - newest).total_seconds() < seconds:
            return
        self._sync(request)

    def sync_now_view(self, request):
        if not self.has_change_permission(request):
            raise PermissionDenied
        self._sync(request)
        return redirect('admin:registration_registration_changelist')

    def _sync(self, request):
        """Pull from Google, reporting the outcome as admin messages.

        Never raises: a reviewer must still be able to work on what already
        arrived when Google is unreachable.
        """
        try:
            results = sync_all(build_client())
        except Exception as error:
            logger.exception('Sync from the admin failed')
            self.message_user(
                request, _('Could not pull from Google: %s') % error, messages.WARNING)
            return

        created = sum(r.created for r in results)
        updated = sum(r.updated for r in results)
        failed = sum(r.failed for r in results)

        if created or updated:
            self.message_user(request, _('Pulled %(created)d new and %(updated)d updated '
                                         'registration(s).') % {'created': created,
                                                                'updated': updated},
                              messages.SUCCESS)
        if failed:
            self.message_user(request, _('%d response(s) could not be imported; see the '
                                         'log.') % failed, messages.WARNING)
```

- [ ] **Step 5: Add the button**

`templates/admin/registration/registration/change_list.html`:

```html
{% extends "admin/change_list.html" %}
{% load i18n %}

{% block object-tools-items %}
  <li>
    <a href="{% url 'admin:registration_registration_sync_now' %}">
      {% trans "Sync now" %}
    </a>
  </li>
  {{ block.super }}
{% endblock %}
```

- [ ] **Step 6: Run the tests**

Run: `.venv/bin/pytest registration/tests/test_admin_autosync.py -v` — all 8 pass.
Run: `.venv/bin/pytest` — whole suite.
Run: `.venv/bin/python manage.py makemigrations --check --dry-run` — no changes.

- [ ] **Step 7: Document it**

In `README.md` and `docs/operations.md`, say that the queue pulls automatically
when opened, at most once per `ADMIN_AUTOSYNC_SECONDS`, that the **Sync now**
button forces it, and that cron remains the mechanism that keeps the queue
current when nobody has it open.

- [ ] **Step 8: Commit**

```bash
git add registration/admin.py orgreg/settings.py .env.example templates \
        registration/tests/test_admin_autosync.py README.md docs/operations.md
git commit -m "feat: pull new submissions when the review queue is opened"
```

---

### Task 16: Approve and reject from the registration page

Added 2026-09-22 at the owner's request. Today the only way to decide is to
leave the detail page, return to the list, tick a checkbox and pick a bulk
action — while the thing you need in order to decide (the proof file, the
applicant's answers) is on the page you just left.

**Goal:** a reviewer opens a registration, reads it, types a note, and clicks
**Approve** or **Reject** on that same page. The bulk actions stay for batches.

**Files:**
- Modify: `registration/admin.py`
- Create: `templates/admin/registration/registration/submit_line.html`
- Test: `registration/tests/test_review_buttons.py`

**Interfaces:**
- Consumes: `Registration.approve` / `.reject` (Task 2), `RegistrationAdmin` (Task 10).
- Produces: `RegistrationAdmin.response_change` handling `_approve` and `_reject`.

**How Django orders this, which the implementation depends on:** the admin saves
the form *before* calling `response_change`. So by the time we act, whatever the
reviewer typed into `review_note` and `name` is already on the object. Approve
and reject therefore pass the note that was just saved, rather than trying to
read it out of `request.POST` themselves.

**The rules this must not break:**
- A decision is never silently overwritten. A crafted POST naming `_approve` on
  an already-decided row must leave it alone — `Registration.approve`/`.reject`
  already return `False` in that case, so report it rather than ignoring it.
- A rejection always carries a reason. If `review_note` is empty when Reject is
  clicked, the row stays pending and the reviewer is told why.
- Deciding requires change permission, exactly as the bulk actions do.

- [ ] **Step 1: Write the failing tests**

`registration/tests/test_review_buttons.py`:

```python
import pytest
from django.contrib.auth.models import Group, Permission, User
from django.utils import timezone

from registration.models import REVIEWERS_GROUP, Registration


def make(response_id='r1', state=Registration.State.PENDING):
    return Registration.objects.create(
        form_id='form-new', response_id=response_id, submitted_at=timezone.now(),
        kind=Registration.Kind.NEW, raw_response={}, applicant_name='Nguyen Van A',
        vnoj_username='truc', state=state)


def url(registration):
    return '/admin/registration/registration/%d/change/' % registration.pk


@pytest.fixture
def reviewer_client(client, db):
    reviewer = User.objects.create_user('rev', password='pw', is_staff=True)
    reviewer.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
    client.force_login(reviewer)
    client.reviewer = reviewer
    return client


@pytest.mark.django_db
def test_the_buttons_appear_on_a_pending_registration(reviewer_client):
    content = reviewer_client.get(url(make())).content

    assert b'_approve' in content
    assert b'_reject' in content


@pytest.mark.django_db
def test_the_buttons_are_absent_once_decided(reviewer_client):
    decided = make(state=Registration.State.APPROVED)

    content = reviewer_client.get(url(decided)).content

    assert b'_approve' not in content
    assert b'_reject' not in content


@pytest.mark.django_db
def test_approve_decides_and_keeps_what_was_typed(reviewer_client):
    pending = make()

    reviewer_client.post(url(pending), {'_approve': '1', 'review_note': 'looks fine',
                                        'name': 'Alpha Club'}, follow=True)

    pending.refresh_from_db()
    assert pending.state == Registration.State.APPROVED
    assert pending.reviewer == reviewer_client.reviewer
    assert pending.reviewed_at is not None
    assert pending.review_note == 'looks fine'
    assert pending.name == 'Alpha Club'


@pytest.mark.django_db
def test_reject_records_the_typed_reason(reviewer_client):
    pending = make()

    reviewer_client.post(url(pending), {'_reject': '1',
                                        'review_note': 'proof unreadable',
                                        'name': ''}, follow=True)

    pending.refresh_from_db()
    assert pending.state == Registration.State.REJECTED
    assert pending.review_note == 'proof unreadable'


@pytest.mark.django_db
def test_reject_without_a_reason_leaves_it_pending(reviewer_client):
    pending = make()

    response = reviewer_client.post(url(pending), {'_reject': '1', 'review_note': '',
                                                   'name': ''}, follow=True)

    pending.refresh_from_db()
    assert pending.state == Registration.State.PENDING
    assert b'reason' in response.content.lower()


@pytest.mark.django_db
def test_a_crafted_approve_cannot_overturn_a_decision(reviewer_client):
    other = User.objects.create_user('other')
    decided = make()
    decided.reject(other, 'no')

    reviewer_client.post(url(decided), {'_approve': '1', 'review_note': 'no',
                                        'name': ''}, follow=True)

    decided.refresh_from_db()
    assert decided.state == Registration.State.REJECTED
    assert decided.reviewer == other


@pytest.mark.django_db
def test_a_view_only_reviewer_cannot_decide(client, db):
    viewer = User.objects.create_user('viewer', password='pw', is_staff=True)
    viewer.user_permissions.add(Permission.objects.get(codename='view_registration'))
    client.force_login(viewer)
    pending = make()

    client.post(url(pending), {'_approve': '1', 'review_note': '', 'name': ''})

    pending.refresh_from_db()
    assert pending.state == Registration.State.PENDING


@pytest.mark.django_db
def test_plain_save_still_just_saves(reviewer_client):
    pending = make()

    reviewer_client.post(url(pending), {'_save': '1', 'review_note': 'thinking',
                                        'name': ''}, follow=True)

    pending.refresh_from_db()
    assert pending.state == Registration.State.PENDING
    assert pending.review_note == 'thinking'
```

- [ ] **Step 2: Run them and watch them fail**

Run: `.venv/bin/pytest registration/tests/test_review_buttons.py -v`
Expected: FAIL — no buttons, and `_approve` does nothing.

- [ ] **Step 3: Handle the buttons in `RegistrationAdmin`**

Add to `RegistrationAdmin`. `redirect` and `messages` are already imported.

```python
    def response_change(self, request, obj):
        """Act on the Approve / Reject buttons on the change page.

        Django has already saved the form by the time this runs, so whatever the
        reviewer typed into review_note and name is on `obj` — that is the note
        the decision records.
        """
        decision = '_approve' if '_approve' in request.POST else (
            '_reject' if '_reject' in request.POST else None)
        if decision is None:
            return super().response_change(request, obj)

        if not self.has_change_permission(request, obj):
            raise PermissionDenied

        if decision == '_reject' and not obj.review_note.strip():
            self.message_user(request, _('Give a reason before rejecting.'),
                              messages.ERROR)
            return redirect(request.path)

        done = (obj.approve(request.user, obj.review_note) if decision == '_approve'
                else obj.reject(request.user, obj.review_note))

        if done:
            self.message_user(request, _('Registration %(state)s.') % {
                'state': obj.get_state_display().lower()}, messages.SUCCESS)
        else:
            self.message_user(request, _('Already reviewed — left unchanged.'),
                              messages.WARNING)

        return redirect('admin:registration_registration_changelist')
```

- [ ] **Step 4: Add the buttons to the form**

`templates/admin/registration/registration/submit_line.html`:

```html
{% extends "admin/submit_line.html" %}
{% load i18n %}

{% block submit-row %}
  {% if original.is_pending and has_change_permission %}
    <input type="submit" value="{% trans 'Approve' %}" name="_approve">
    <input type="submit" value="{% trans 'Reject' %}" name="_reject">
  {% endif %}
  {{ block.super }}
{% endblock %}
```

- [ ] **Step 5: Verify**

Run: `.venv/bin/pytest registration/tests/test_review_buttons.py -v` — all 8 pass.
Run: `.venv/bin/pytest` — whole suite.
Run: `.venv/bin/python manage.py check` and `makemigrations --check --dry-run`.
