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
