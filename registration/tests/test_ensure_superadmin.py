import pytest
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command


@pytest.mark.django_db
def test_creates_the_account_when_absent(settings):
    settings.SUPERADMIN_USERNAME = 'boss'
    settings.SUPERADMIN_EMAIL = 'boss@example.com'
    settings.SUPERADMIN_PASSWORD = 'a-long-enough-password'

    call_command('ensure_superadmin')

    user = User.objects.get(username='boss')
    assert user.is_superuser and user.is_staff
    assert user.check_password('a-long-enough-password')


@pytest.mark.django_db
def test_does_not_reset_an_existing_password(settings):
    settings.SUPERADMIN_USERNAME = 'boss'
    settings.SUPERADMIN_PASSWORD = 'from-the-environment'
    User.objects.create_superuser('boss', 'boss@example.com', 'rotated-by-hand')

    call_command('ensure_superadmin')

    assert User.objects.get(username='boss').check_password('rotated-by-hand')


@pytest.mark.django_db
def test_restores_staff_and_superuser_flags(settings):
    settings.SUPERADMIN_USERNAME = 'boss'
    settings.SUPERADMIN_PASSWORD = 'a-long-enough-password'
    User.objects.create_user('boss', 'boss@example.com', 'pw',
                             is_staff=False, is_superuser=False)

    call_command('ensure_superadmin')

    user = User.objects.get(username='boss')
    assert user.is_superuser and user.is_staff


@pytest.mark.django_db
def test_running_twice_is_idempotent(settings):
    settings.SUPERADMIN_USERNAME = 'boss'
    settings.SUPERADMIN_PASSWORD = 'a-long-enough-password'

    call_command('ensure_superadmin')
    call_command('ensure_superadmin')

    assert User.objects.filter(username='boss').count() == 1


@pytest.mark.django_db
def test_refuses_to_create_without_a_password(settings):
    settings.SUPERADMIN_USERNAME = 'boss'
    settings.SUPERADMIN_PASSWORD = ''

    with pytest.raises(CommandError):
        call_command('ensure_superadmin')

    assert not User.objects.filter(username='boss').exists()
