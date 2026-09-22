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


@pytest.mark.django_db
def test_mixed_valid_and_invalid_form_ids_are_rejected(settings, patched_client):
    settings.GOOGLE_FORMS = dict(FORMS, **{
        'form-kyc': {'kind': 'kyc', 'map': {'q-name': 'applicant_name'}}})

    with pytest.raises(CommandError):
        call_command('sync_responses', form=['form-new', 'form-nope', 'form-kyc'])

    # Verify no responses were synced
    assert patched_client.listed == []
    assert Registration.objects.count() == 0


@pytest.mark.django_db
def test_malformed_since_raises_command_error(settings, patched_client):
    settings.GOOGLE_FORMS = FORMS

    with pytest.raises(CommandError) as exc_info:
        call_command('sync_responses', since='not-a-date')

    assert 'Invalid --since value' in str(exc_info.value)


@pytest.mark.django_db
def test_naive_since_is_treated_as_utc_not_server_local_time(settings, patched_client):
    # TIME_ZONE is Asia/Ho_Chi_Minh (UTC+7). A naive --since must not be
    # silently reinterpreted in that zone by GoogleClient.build_filter's
    # .astimezone(utc) — that would shift a manual backfill by 7 hours.
    settings.GOOGLE_FORMS = FORMS

    call_command('sync_responses', since='2026-09-01T00:00:00')

    assert patched_client.listed[-1][1] == datetime.datetime(
        2026, 9, 1, tzinfo=datetime.timezone.utc)


@pytest.mark.django_db
def test_form_combined_with_retry_files_is_rejected(settings, patched_client):
    settings.GOOGLE_FORMS = FORMS

    with pytest.raises(CommandError) as exc_info:
        call_command('sync_responses', form=['form-new'], retry_files=True)

    assert '--retry-files' in str(exc_info.value)
    assert patched_client.listed == []


@pytest.mark.django_db
def test_retry_files_failure_message_does_not_call_it_a_form(settings, monkeypatch):
    settings.GOOGLE_FORMS = FORMS
    Registration.objects.create(
        form_id='form-new', response_id='r1', submitted_at=datetime.datetime.now(
            tz=datetime.timezone.utc),
        kind='new', raw_response={},
        proof_files=[{'file_id': 'drive-1', 'name': 'id.jpg',
                      'url': 'https://drive.google.com/file/d/drive-1/view',
                      'error': 'boom'}])
    client = FakeGoogleClient({}, {}, fail_files={'drive-1'})
    monkeypatch.setattr('registration.management.commands.sync_responses.build_client',
                        lambda: client)

    with pytest.raises(CommandError) as exc_info:
        call_command('sync_responses', retry_files=True)

    message = str(exc_info.value)
    assert 'forms' not in message
    assert 'retry' in message.lower()
