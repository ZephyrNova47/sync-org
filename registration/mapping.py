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

# The radio sends its visible Vietnamese label; the model stores a choice value.
# An unrecognised label is stored verbatim rather than dropped, so a renamed
# option shows up in the queue instead of vanishing.
CHOICE_VALUES = {
    'organization_type': {
        'Tổ chức cá nhân': 'personal',
        'Tổ chức trường học': 'school',
    },
}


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
    skipped_uploads: list = dataclasses.field(default_factory=list)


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
    skipped_uploads = []

    for question_id, answer in (response.get('answers') or {}).items():
        field = field_map.get(question_id)
        if field is None:
            unknown.append(question_id)
            continue

        if 'fileUploadAnswers' in answer:
            for upload in (answer.get('fileUploadAnswers') or {}).get('answers', []):
                file_id = upload.get('fileId')
                if file_id is None:
                    skipped_uploads.append(question_id)
                    continue
                uploads.append(ProofUpload(file_id=file_id,
                                           name=upload.get('fileName', file_id)))
        elif field != PROOF_FIELD:
            values = [a.get('value', '') for a in
                      (answer.get('textAnswers') or {}).get('answers', [])]
            value = ', '.join(v for v in values if v)
            fields[field] = CHOICE_VALUES.get(field, {}).get(value, value)

    submitted = response.get('lastSubmittedTime') or response['createTime']

    return MappedResponse(
        response_id=response['responseId'],
        form_id=form_id,
        kind=config['kind'],
        submitted_at=_parse_time(submitted),
        fields=fields,
        uploads=uploads,
        unknown_question_ids=sorted(unknown),
        skipped_uploads=sorted(skipped_uploads),
        raw=response,
    )
