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
