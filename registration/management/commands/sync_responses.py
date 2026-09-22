import datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from registration.google import build_client
from registration.sync import retry_proof_files, sync_all


class Command(BaseCommand):
    help = 'Mirror new Google Form responses into the review queue.'

    def add_arguments(self, parser):
        parser.add_argument('--form', action='append', dest='form',
                            help='Only sync this form ID. Repeatable.')
        parser.add_argument('--since', dest='since',
                            help='Read responses newer than this RFC 3339 timestamp, '
                                 'ignoring the stored watermark. A timestamp with no '
                                 'UTC offset (e.g. 2026-09-01T00:00:00) is treated as '
                                 'UTC, not the server local time zone.')
        parser.add_argument('--full', action='store_true',
                            help='Read every response, ignoring the watermark. Safe: '
                                 'response IDs are unique, so nothing is duplicated.')
        parser.add_argument('--retry-files', action='store_true', dest='retry_files',
                            help='Do not read responses; only re-attempt proof file '
                                 'downloads that failed earlier.')

    def handle(self, *args, **options):
        # Validate arguments FIRST, before building client
        form_ids = options['form']
        retry_files = options['retry_files']

        if retry_files and form_ids:
            raise CommandError('--form cannot be combined with --retry-files: '
                               '--retry-files operates across all registrations, '
                               'not one form.')

        if form_ids:
            unknown = [f for f in form_ids if f not in settings.GOOGLE_FORMS]
            if unknown:
                raise CommandError('Not a configured form ID: %s' % ', '.join(unknown))

        since = None
        if options['since']:
            try:
                since = datetime.datetime.fromisoformat(
                    options['since'].replace('Z', '+00:00'))
            except ValueError:
                raise CommandError('Invalid --since value %r; expected an RFC 3339 timestamp '
                                   'such as 2026-09-01T00:00:00Z' % options['since'])
            if since.tzinfo is None:
                # A naive datetime would otherwise be reinterpreted in the
                # server's local time zone by GoogleClient.build_filter's
                # .astimezone(utc) call — a silent shift on a manual backfill.
                since = since.replace(tzinfo=datetime.timezone.utc)

        # Build client after validation
        client = build_client()

        if retry_files:
            results = [retry_proof_files(client)]
        else:
            results = sync_all(client, form_ids=form_ids, since=since, full=options['full'])

        for result in results:
            style = self.style.SUCCESS if result.ok else self.style.ERROR
            self.stdout.write(style(str(result)))

        failures = [r for r in results if not r.ok]
        if failures:
            # Exit non-zero so cron surfaces it. The successful rows are already saved.
            if retry_files:
                raise CommandError('The retry run had errors; see the log.')
            raise CommandError('%d of %d forms had errors; see the log.'
                               % (len(failures), len(results)))
