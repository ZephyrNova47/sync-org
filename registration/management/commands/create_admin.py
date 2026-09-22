from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Create or repair the seeded super administrator. Safe to run on every deploy.'

    def handle(self, *args, **options):
        User = get_user_model()
        username = settings.SUPERADMIN_USERNAME

        user = User.objects.filter(username=username).first()
        if user is None:
            if not settings.SUPERADMIN_PASSWORD:
                raise CommandError(
                    'SUPERADMIN_PASSWORD is not set, so the super administrator '
                    '%r cannot be created.' % username,
                )
            User.objects.create_superuser(
                username, settings.SUPERADMIN_EMAIL, settings.SUPERADMIN_PASSWORD,
            )
            self.stdout.write(self.style.SUCCESS('Created super administrator %r.' % username))
            return

        # The account exists. Never touch the password: it may have been rotated
        # deliberately, and a redeploy must not undo that.
        if not (user.is_staff and user.is_superuser):
            user.is_staff = user.is_superuser = True
            user.save(update_fields=['is_staff', 'is_superuser'])
            self.stdout.write(self.style.WARNING(
                'Restored staff and superuser flags on %r.' % username))
        else:
            self.stdout.write('Super administrator %r is already correct.' % username)
