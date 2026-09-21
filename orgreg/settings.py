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

# Proof uploads are identity documents. MEDIA_ROOT is deliberately NOT served
# by the web server; the only way to read a file is the staff-only view.
MEDIA_ROOT = Path(os.environ.get('MEDIA_ROOT', BASE_DIR / 'media'))
MEDIA_URL = None
PROOF_DIR = 'proof'

# Super administrator, seeded by `manage.py ensure_superadmin`.
SUPERADMIN_USERNAME = os.environ.get('SUPERADMIN_USERNAME', 'admin')
SUPERADMIN_EMAIL = os.environ.get('SUPERADMIN_EMAIL', 'admin@example.com')
SUPERADMIN_PASSWORD = os.environ.get('SUPERADMIN_PASSWORD', '')

# How far before the watermark each poll re-reads, to tolerate clock skew and
# out-of-order arrival. Re-seeing a response is harmless: response_id is unique.
SYNC_OVERLAP = datetime.timedelta(minutes=5)

GOOGLE_CREDENTIALS_FILE = os.environ.get('GOOGLE_CREDENTIALS_FILE', '')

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
