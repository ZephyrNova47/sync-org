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


def test_fake_client_returns_the_stored_form_and_records_the_request():
    form_definition = {'items': [{'questionItem': {'question': {'questionId': 'q1'}}}]}
    fake = FakeGoogleClient(responses={}, files={}, forms={'form-a': form_definition})

    assert fake.get_form('form-a') is form_definition
    assert fake.got_forms == ['form-a']


def test_fake_client_raises_for_a_file_marked_as_failing():
    fake = FakeGoogleClient(responses={}, files={'drive-1': b'x'}, fail_files={'drive-1'})

    try:
        fake.download_file('drive-1')
    except Exception as e:
        assert 'drive-1' in str(e)
    else:
        raise AssertionError('expected a failure')
