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


def test_skips_upload_entry_missing_file_id():
    """An upload entry missing fileId is skipped, not raised. Other answers map normally."""
    response = dict(RESPONSE, answers=dict(RESPONSE['answers'], **{
        'q-proof': {'questionId': 'q-proof',
                    'fileUploadAnswers': {'answers': [
                        {'fileId': 'drive-1', 'fileName': 'good.jpg'},
                        {'fileName': 'bad-no-id.jpg'},  # Missing fileId
                        {'fileId': 'drive-2', 'fileName': 'also-good.pdf'},
                    ]}},
    }))

    mapped = map_response(response, 'form-new', CONFIG)

    # Mapping succeeds, malformed entry skipped, good entries collected
    assert len(mapped.uploads) == 2
    assert mapped.uploads[0].file_id == 'drive-1'
    assert mapped.uploads[1].file_id == 'drive-2'
    # Skipped upload is tracked
    assert mapped.skipped_uploads == ['q-proof']
    # Other fields still map correctly
    assert mapped.fields['applicant_name'] == 'Nguyen Van A'


def test_handles_null_text_answers():
    """Explicitly null textAnswers does not crash. Other answers map normally."""
    response = dict(RESPONSE, answers={
        'q-name': RESPONSE['answers']['q-name'],  # Good answer
        'q-email': {'questionId': 'q-email', 'textAnswers': None},  # Null instead of dict
    })

    mapped = map_response(response, 'form-new', CONFIG)

    # Mapping succeeds despite null textAnswers
    assert mapped.fields['applicant_name'] == 'Nguyen Van A'
    # Null textAnswers yields an empty field (needed for sync engine update path)
    assert mapped.fields['email'] == ''


def test_the_organization_type_radio_maps_to_a_stored_choice():
    config = {'kind': 'new', 'map': {'41b3d04d': 'organization_type'}}
    response = {
        'responseId': 'r1', 'createTime': '2026-09-20T03:00:00Z',
        'answers': {'41b3d04d': {'questionId': '41b3d04d', 'textAnswers': {
            'answers': [{'value': 'Tổ chức trường học'}]}}},
    }

    mapped = map_response(response, 'form-new', config)

    assert mapped.fields['organization_type'] == 'school'


def test_an_unrecognised_organization_type_label_is_stored_verbatim():
    """A renamed radio option has no entry in CHOICE_VALUES; the raw label is
    kept rather than dropped, so the queue surfaces the drift instead of
    silently losing the response."""
    config = {'kind': 'new', 'map': {'41b3d04d': 'organization_type'}}
    response = {
        'responseId': 'r1', 'createTime': '2026-09-20T03:00:00Z',
        'answers': {'41b3d04d': {'questionId': '41b3d04d', 'textAnswers': {
            'answers': [{'value': 'Tổ chức doanh nghiệp'}]}}},
    }

    mapped = map_response(response, 'form-new', config)

    assert mapped.fields['organization_type'] == 'Tổ chức doanh nghiệp'


def test_handles_null_file_upload_answers():
    """Explicitly null fileUploadAnswers does not crash. Other answers map normally."""
    response = dict(RESPONSE, answers={
        'q-name': RESPONSE['answers']['q-name'],  # Good answer
        'q-proof': {'questionId': 'q-proof', 'fileUploadAnswers': None},  # Null instead of dict
    })

    mapped = map_response(response, 'form-new', CONFIG)

    # Mapping succeeds despite null fileUploadAnswers
    assert mapped.fields['applicant_name'] == 'Nguyen Van A'
    # Null fileUploadAnswers yields no uploads
    assert mapped.uploads == []
    assert mapped.skipped_uploads == []
