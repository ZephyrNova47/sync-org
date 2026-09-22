"""Thin wrappers over the two Google APIs this service reads.

Deliberately thin: everything interesting is in sync.py, which is tested
against FakeGoogleClient so no test needs a credential or a network.
"""

import datetime
import io
import logging
import time

from django.conf import settings

logger = logging.getLogger(__name__)

SCOPES = [
    'https://www.googleapis.com/auth/forms.responses.readonly',
    'https://www.googleapis.com/auth/drive.readonly',
]


class GoogleClient:
    def __init__(self, forms_service, drive_service):
        self._forms = forms_service
        self._drive = drive_service

    @staticmethod
    def build_filter(since):
        """The Forms API filter grammar accepts only `timestamp > "<RFC3339>"`."""
        if since is None:
            return None
        return 'timestamp > "%s"' % since.astimezone(
            datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

    def list_responses(self, form_id, since):
        """Yield every response newer than `since`, following pagination."""
        request_args = {'formId': form_id}
        response_filter = self.build_filter(since)
        if response_filter:
            request_args['filter'] = response_filter

        page_token = None
        while True:
            if page_token:
                request_args['pageToken'] = page_token
            page = call_with_retry(
                lambda: self._forms.forms().responses().list(**request_args).execute())
            yield from page.get('responses', [])
            page_token = page.get('nextPageToken')
            if not page_token:
                return

    def get_form(self, form_id):
        """Return one form's definition, including its question IDs."""
        return call_with_retry(lambda: self._forms.forms().get(formId=form_id).execute())

    def download_file(self, file_id):
        """Return the bytes of one Drive file, refusing anything over
        settings.PROOF_MAX_BYTES. Drive reports `size` as a string, and omits
        it for some file types (e.g. native Google Docs); a missing size is
        treated as unknown and the download is allowed rather than blocked."""
        from googleapiclient.http import MediaIoBaseDownload

        metadata = call_with_retry(
            lambda: self._drive.files().get(fileId=file_id, fields='size').execute())
        reported_size = metadata.get('size')
        if reported_size is not None:
            reported_size = int(reported_size)
            if reported_size > settings.PROOF_MAX_BYTES:
                raise ValueError(
                    'Drive file %s is %d bytes, over the %d byte cap (PROOF_MAX_BYTES)'
                    % (file_id, reported_size, settings.PROOF_MAX_BYTES))

        buffer = io.BytesIO()
        downloader = MediaIoBaseDownload(
            buffer, self._drive.files().get_media(fileId=file_id))
        done = False
        while not done:
            _status, done = call_with_retry(downloader.next_chunk)
        return buffer.getvalue()


RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


def _status_of(error):
    """The HTTP status behind a googleapiclient error, or None if it is not one."""
    response = getattr(error, 'resp', None)
    status = getattr(response, 'status', None)
    if status is None:
        status = getattr(error, 'status_code', None)
    try:
        return int(status)
    except (TypeError, ValueError):
        return None


def call_with_retry(operation, *, attempts=5, sleep=time.sleep):
    """Run `operation`, retrying transient Google failures with backoff.

    Only rate limiting and server errors are retried. A 401, 403 or 404 means
    the credentials or the form ID are wrong, and waiting will not fix it, so
    those surface immediately rather than delaying the rest of the batch.
    """
    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except Exception as error:
            status = _status_of(error)
            if status not in RETRYABLE_STATUSES or attempt == attempts:
                raise
            delay = 2 ** (attempt - 1)
            logger.warning('Google returned %s; retrying in %ss (attempt %d of %d)',
                           status, delay, attempt, attempts)
            sleep(delay)


def build_client():
    """Build a GoogleClient from the configured credentials file."""
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    if not settings.GOOGLE_CREDENTIALS_FILE:
        raise RuntimeError('GOOGLE_CREDENTIALS_FILE is not set.')

    credentials = service_account.Credentials.from_service_account_file(
        settings.GOOGLE_CREDENTIALS_FILE, scopes=SCOPES)

    return GoogleClient(
        forms_service=build('forms', 'v1', credentials=credentials, cache_discovery=False),
        drive_service=build('drive', 'v3', credentials=credentials, cache_discovery=False),
    )
