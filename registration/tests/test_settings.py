import datetime
import logging

from django.conf import settings


def test_registration_app_is_installed():
    assert 'registration' in settings.INSTALLED_APPS


def test_registration_logger_is_configured_with_a_formatted_handler():
    # Without LOGGING configuring it, 'registration' has no handler in its
    # chain and falls through to logging.lastResort: bare text on stderr, no
    # timestamp/level/name, and anything below WARNING silently dropped. That
    # would break every operator-facing warning the two sync rules rest on.
    logger = logging.getLogger('registration')
    assert logger.handlers, 'the registration logger has no handler configured'
    assert logger.level == logging.INFO
    assert logger.propagate is False

    handler = logger.handlers[0]
    assert handler.formatter is not None
    formatted = handler.formatter.format(logging.LogRecord(
        name='registration.sync', level=logging.WARNING, pathname=__file__,
        lineno=1, msg='test message', args=(), exc_info=None))
    assert 'test message' in formatted
    assert 'WARNING' in formatted
    assert 'registration.sync' in formatted


def test_sync_settings_have_expected_types():
    assert isinstance(settings.GOOGLE_FORMS, dict)
    assert isinstance(settings.SYNC_OVERLAP, datetime.timedelta)
    assert settings.PROOF_DIR == 'proof'


def test_media_root_is_not_served_statically():
    # Proof uploads are identity documents: no URL may map to them.
    assert settings.MEDIA_URL is None
    assert not str(settings.MEDIA_ROOT).startswith(str(settings.STATIC_ROOT))
