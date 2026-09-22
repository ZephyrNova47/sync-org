import datetime
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

from registration.forms_map import KYC_MAP, NEW_ORG_MAP  # noqa: E402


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

# Everything the two rules in registration/sync.py rest on — unmapped question
# IDs, a decision-after-review warning, failed Drive downloads — is logged
# through `registration.*`. Without this, Django's default config leaves that
# logger unhandled and its records fall through to logging.lastResort: bare
# text on stderr, no timestamp, no level, and anything below WARNING dropped.
# No file handler here: cron already redirects stdout/stderr to a log file,
# and a path configured here would need to exist on every host.
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'registration': {
            'format': '{asctime} {levelname} {name}: {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'registration',
        },
    },
    'loggers': {
        'registration': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
    },
}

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

# Opening the review queue pulls new responses, at most this often. Filtering,
# searching and paging all re-render the changelist, so an unthrottled pull
# would make every interaction wait on Google. 0 disables it and leaves the
# cron job as the only source.
ADMIN_AUTOSYNC_SECONDS = int(os.environ.get('ADMIN_AUTOSYNC_SECONDS', '60'))

GOOGLE_CREDENTIALS_FILE = os.environ.get('GOOGLE_CREDENTIALS_FILE', '')

# Refuse to download a Drive proof file bigger than this: an actual
# MemoryError would kill the sync process mid-batch, and cron would retry it
# every five minutes forever. 25 MiB is comfortably above an ID photo or a
# scanned PDF and well below anything that threatens the process.
PROOF_MAX_BYTES = int(os.environ.get('PROOF_MAX_BYTES') or 25 * 1024 * 1024)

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
