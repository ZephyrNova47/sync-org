import datetime
import logging

import pytest
from django.contrib.auth.models import User

from registration.mapping import map_response
from registration.models import Registration, SyncCursor
from registration.sync import import_response, retry_proof_files, sync_all, sync_form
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
def test_the_watermark_does_not_advance_past_a_failed_response():
    # This response has a submitted-at timestamp buried in its raw payload,
    # but map_response never gets far enough to read it out: it dies on the
    # missing responseId. It must not be able to push the watermark forward.
    broken = {'createTime': '2026-09-20T04:00:00Z',
              'lastSubmittedTime': '2026-09-20T04:00:00Z', 'answers': {}}
    client = FakeGoogleClient({'form-new': [
        broken,
        response('r2', submitted='2026-09-21T09:30:00Z'),
    ]}, {})

    result = sync_form('form-new', CONFIG, client)

    assert result.failed == 1
    assert result.created == 1
    cursor = SyncCursor.objects.get(form_id='form-new')
    assert cursor.last_synced_at is None

    sync_form('form-new', CONFIG, client)

    _form_id, since = client.listed[-1]
    assert since is None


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
def test_an_oversized_file_still_creates_the_row_with_a_drive_url():
    # A file over PROOF_MAX_BYTES must be handled exactly like any other
    # download failure: _download_one catches it, records the Drive link and
    # the error, and the submission is not lost.
    client = FakeGoogleClient({'form-new': [response('r1', files=['drive-1'])]},
                              {'drive-1': b'x'}, oversized_files={'drive-1'})

    result = sync_form('form-new', CONFIG, client)

    assert result.created == 1
    entry = Registration.objects.get(response_id='r1').proof_files[0]
    assert 'path' not in entry
    assert entry['url'] == 'https://drive.google.com/file/d/drive-1/view'
    assert entry['error']


@pytest.mark.django_db
def test_edited_proof_files_are_reconciled_by_file_id():
    client = FakeGoogleClient(
        {'form-new': [response('r1', files=['drive-1'])]},
        {'drive-1': b'OLD', 'drive-2': b'NEW'})
    sync_form('form-new', CONFIG, client)

    client.responses['form-new'] = [response('r1', files=['drive-2'])]
    sync_form('form-new', CONFIG, client, full=True)

    entries = Registration.objects.get(response_id='r1').proof_files
    assert len(entries) == 1
    assert entries[0]['file_id'] == 'drive-2'
    assert entries[0]['path'].startswith('proof/')
    assert 'drive-2' in client.downloaded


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
def test_retry_files_repairs_a_reviewed_row_but_logs_a_warning(caplog):
    # --retry-files is the documented recovery for an unshared Drive folder,
    # so it must still repair a row that has already been approved or
    # rejected — but that must be on the record, not silent.
    client = FakeGoogleClient({'form-new': [response('r1', files=['drive-1'])]},
                              {'drive-1': b'JPEGDATA'}, fail_files={'drive-1'})
    sync_form('form-new', CONFIG, client)
    reviewer = User.objects.create_user('rev')
    registration = Registration.objects.get(response_id='r1')
    registration.approve(reviewer, 'fine')

    client.fail_files.clear()
    # LOGGING (orgreg/settings.py) sets propagate=False on the 'registration'
    # logger so its records never reach the root logger caplog listens on by
    # default — attach caplog's handler directly to see them.
    logging.getLogger('registration').addHandler(caplog.handler)
    with caplog.at_level('WARNING', logger='registration'):
        retry_proof_files(client)

    registration.refresh_from_db()
    assert registration.proof_files[0]['path'].startswith('proof/')
    assert any(
        str(registration.pk) in message and 'approved' in message
        for message in caplog.messages)


@pytest.mark.django_db
def test_an_unknown_field_in_the_map_fails_the_update_path_too():
    # forms_map.py pointing a question at a nonexistent model field must be
    # loud on both the create path (a TypeError from Registration.create, not
    # silenced anywhere) and the update path — previously setattr() on the
    # update path swallowed it silently instead of raising.
    client = FakeGoogleClient({}, {})
    good = map_response(response('r1'), 'form-new', CONFIG)
    import_response(good, client)

    bad_config = {'kind': 'new', 'map': {'q-name': 'no_such_field'}}
    bad = map_response(response('r1', name='New'), 'form-new', bad_config)

    with pytest.raises(TypeError):
        import_response(bad, client)


@pytest.mark.django_db
def test_sync_form_records_an_unknown_update_field_as_a_batch_failure_not_a_crash():
    # Through sync_form (the batch entry point), the same misconfiguration
    # must not abort the run — rule 1: one bad response must not cost the
    # rest of the batch.
    client = FakeGoogleClient({'form-new': [response('r1')]}, {})
    sync_form('form-new', CONFIG, client)

    bad_config = {'kind': 'new', 'map': {'q-name': 'no_such_field'}}
    client.responses['form-new'] = [response('r1', name='New')]

    result = sync_form('form-new', bad_config, client, full=True)

    assert result.failed == 1
    assert Registration.objects.get(response_id='r1').applicant_name == 'Nguyen Van A'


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
