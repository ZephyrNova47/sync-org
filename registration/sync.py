"""Mirror Google Form responses into Registration rows.

Two rules shape everything here. A submission must never be lost: one bad
response, one unmappable question or one unreachable Drive file must not stop
the batch or discard what did arrive. And a decision must never be silently
undone: once a reviewer has acted, a later edit by the respondent is recorded
as a warning rather than written over their judgement.
"""

import dataclasses
import logging
import os
import uuid

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from registration.mapping import map_response
from registration.models import Registration, SyncCursor

logger = logging.getLogger(__name__)

DRIVE_VIEW_URL = 'https://drive.google.com/file/d/%s/view'


@dataclasses.dataclass
class SyncResult:
    form_id: str
    created: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    errors: list = dataclasses.field(default_factory=list)

    @property
    def ok(self):
        return self.failed == 0 and not self.errors

    def __str__(self):
        return ('%s: %d created, %d updated, %d skipped, %d failed'
                % (self.form_id, self.created, self.updated, self.skipped, self.failed))


def _store_bytes(name, content):
    """Write one proof file under MEDIA_ROOT and return its relative path."""
    extension = os.path.splitext(name)[1].lower()
    relative = os.path.join(settings.PROOF_DIR, '%s%s' % (uuid.uuid4(), extension))
    absolute = os.path.join(settings.MEDIA_ROOT, relative)
    os.makedirs(os.path.dirname(absolute), exist_ok=True)
    with open(absolute, 'wb') as handle:
        handle.write(content)
    return relative


def _download_one(upload, client):
    """Return the entry for one upload. A failure yields a Drive link, not an
    exception: the reviewer can still follow it, and --retry-files can fix it."""
    entry = {'file_id': upload.file_id, 'name': upload.name}
    try:
        entry['path'] = _store_bytes(upload.name, client.download_file(upload.file_id))
    except Exception as error:
        logger.warning('Could not download proof file %s: %s', upload.file_id, error)
        entry['url'] = DRIVE_VIEW_URL % upload.file_id
        entry['error'] = str(error)
    return entry


def store_proof_files(mapped, client):
    return [_download_one(upload, client) for upload in mapped.uploads]


def import_response(mapped, client):
    """Create or update one Registration. Returns (row, 'created'|'updated'|'skipped')."""
    if mapped.unknown_question_ids:
        logger.warning('Form %s: unmapped question IDs %s — answers kept in raw_response',
                       mapped.form_id, ', '.join(mapped.unknown_question_ids))

    if mapped.skipped_uploads:
        logger.warning('Form %s: upload answers with no fileId for questions %s — '
                       'skipped, kept in raw_response',
                       mapped.form_id, ', '.join(mapped.skipped_uploads))

    with transaction.atomic():
        existing = Registration.objects.select_for_update().filter(
            response_id=mapped.response_id).first()

        if existing is not None and not existing.is_pending:
            logger.warning('Response %s changed after it was %s — leaving it alone',
                           mapped.response_id, existing.state)
            return existing, 'skipped'

        values = {
            'form_id': mapped.form_id,
            'kind': mapped.kind,
            'submitted_at': mapped.submitted_at,
            'raw_response': mapped.raw,
        }
        values.update(mapped.fields)

        if existing is None:
            values['proof_files'] = store_proof_files(mapped, client)
            return Registration.objects.create(response_id=mapped.response_id, **values), 'created'

        if mapped.uploads:
            kept = {entry['file_id']: entry for entry in existing.proof_files if entry.get('path')}
            values['proof_files'] = [
                kept.get(upload.file_id) or _download_one(upload, client)
                for upload in mapped.uploads
            ]
        valid_fields = {f.name for f in Registration._meta.get_fields()}
        for field, value in values.items():
            if field not in valid_fields:
                # Same misconfiguration the create path hits (a forms_map.py
                # entry naming a field the model does not have); setattr would
                # otherwise swallow it silently instead of failing loudly.
                raise TypeError(
                    'Registration() got an unexpected keyword argument %r' % field)
            setattr(existing, field, value)
        existing.save()
        return existing, 'updated'


def sync_form(form_id, config, client, *, since=None, full=False):
    result = SyncResult(form_id=form_id)
    cursor, _created = SyncCursor.objects.get_or_create(form_id=form_id)

    if full:
        query_from = None
    elif since is not None:
        query_from = since
    elif cursor.last_synced_at is not None:
        query_from = cursor.last_synced_at - settings.SYNC_OVERLAP
    else:
        query_from = None

    newest = cursor.last_synced_at
    try:
        for response in client.list_responses(form_id, query_from):
            try:
                mapped = map_response(response, form_id, config)
                _row, outcome = import_response(mapped, client)
                setattr(result, outcome, getattr(result, outcome) + 1)
                if newest is None or mapped.submitted_at > newest:
                    newest = mapped.submitted_at
            except Exception as error:
                # One bad response must never cost us the rest of the batch.
                logger.exception('Form %s: failed to import a response', form_id)
                result.failed += 1
                result.errors.append(repr(error))
    except Exception as error:
        # Listing itself failed. Leave the watermark alone so the next run retries.
        logger.exception('Form %s: failed to list responses', form_id)
        result.errors.append(repr(error))
        cursor.last_run_at = timezone.now()
        cursor.last_error = str(error)
        cursor.save()
        return result

    if result.failed:
        # A failed response must stay inside the next poll's window, or it is
        # never retried. Holding the mark re-lists work we already have, which
        # is free: response_id is unique, so re-import is a no-op.
        newest = cursor.last_synced_at
    cursor.last_synced_at = newest
    cursor.last_run_at = timezone.now()
    cursor.last_error = '' if result.ok else '; '.join(result.errors)
    cursor.save()
    return result


def sync_all(client, *, form_ids=None, since=None, full=False):
    forms = settings.GOOGLE_FORMS
    selected = form_ids or list(forms)
    return [sync_form(form_id, forms[form_id], client, since=since, full=full)
            for form_id in selected]


def retry_proof_files(client):
    """Re-attempt every proof file that has no local copy."""
    result = SyncResult(form_id='(retry-files)')
    for registration in Registration.objects.exclude(proof_files=[]):
        entries = registration.proof_files
        if all('path' in entry for entry in entries):
            continue

        if not registration.is_pending:
            # Evidence can arrive after a decision (an unshared Drive folder
            # is the documented reason to run --retry-files). The row is
            # still repaired — see the module docstring — but it must be on
            # the record that a reviewed row's files just changed.
            logger.warning('Repairing proof files for registration %s, which is '
                           'already %s', registration.pk, registration.state)

        repaired = []
        for entry in entries:
            if 'path' in entry:
                repaired.append(entry)
                continue
            try:
                path = _store_bytes(entry['name'], client.download_file(entry['file_id']))
            except Exception as error:
                logger.warning('Still cannot download %s: %s', entry['file_id'], error)
                result.failed += 1
                result.errors.append(repr(error))
                repaired.append(entry)
            else:
                repaired.append({'file_id': entry['file_id'], 'name': entry['name'],
                                 'path': path})
        registration.proof_files = repaired
        registration.save(update_fields=['proof_files'])
        result.updated += 1
    return result
