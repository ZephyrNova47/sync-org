import datetime

import pytest
from django.contrib import messages
from django.contrib.auth.models import Group, Permission, User
from django.contrib.messages import get_messages
from django.utils import timezone

from registration.models import REVIEWERS_GROUP, Registration, SyncCursor
from registration.tests.fakes import FakeGoogleClient

URL = '/admin/registration/registration/'
SYNC_NOW = '/admin/registration/registration/sync-now/'
FORMS = {'form-new': {'kind': 'new', 'map': {'q-name': 'applicant_name'}}}


def response(response_id):
    return {'responseId': response_id, 'createTime': '2026-09-20T04:00:00Z',
            'lastSubmittedTime': '2026-09-20T04:00:00Z',
            'answers': {'q-name': {'questionId': 'q-name',
                                   'textAnswers': {'answers': [{'value': 'A'}]}}}}


@pytest.fixture
def reviewer_client(client, db):
    reviewer = User.objects.create_user('rev', password='pw', is_staff=True)
    reviewer.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
    client.force_login(reviewer)
    return client


@pytest.fixture
def patched_client(monkeypatch):
    fake = FakeGoogleClient({'form-new': [response('r1')]}, {})
    monkeypatch.setattr('registration.admin.build_client', lambda: fake)
    return fake


@pytest.mark.django_db
def test_opening_the_queue_pulls_new_responses(settings, reviewer_client, patched_client):
    settings.GOOGLE_FORMS = FORMS
    settings.ADMIN_AUTOSYNC_SECONDS = 60

    reviewer_client.get(URL)

    assert Registration.objects.filter(response_id='r1').exists()


@pytest.mark.django_db
def test_a_recent_sync_suppresses_the_next_pull(settings, reviewer_client, patched_client):
    settings.GOOGLE_FORMS = FORMS
    settings.ADMIN_AUTOSYNC_SECONDS = 60
    SyncCursor.objects.create(form_id='form-new', last_run_at=timezone.now())

    reviewer_client.get(URL)

    assert patched_client.listed == []


@pytest.mark.django_db
def test_a_stale_cursor_allows_the_pull(settings, reviewer_client, patched_client):
    settings.GOOGLE_FORMS = FORMS
    settings.ADMIN_AUTOSYNC_SECONDS = 60
    SyncCursor.objects.create(
        form_id='form-new',
        last_run_at=timezone.now() - datetime.timedelta(seconds=120))

    reviewer_client.get(URL)

    assert patched_client.listed != []


@pytest.mark.django_db
def test_zero_disables_the_auto_pull(settings, reviewer_client, patched_client):
    settings.GOOGLE_FORMS = FORMS
    settings.ADMIN_AUTOSYNC_SECONDS = 0

    reviewer_client.get(URL)

    assert patched_client.listed == []


@pytest.mark.django_db
def test_google_being_unreachable_does_not_break_the_queue(
        settings, reviewer_client, monkeypatch):
    settings.GOOGLE_FORMS = FORMS
    settings.ADMIN_AUTOSYNC_SECONDS = 60

    def explode():
        raise RuntimeError('credentials are wrong')

    monkeypatch.setattr('registration.admin.build_client', explode)

    response_ = reviewer_client.get(URL, follow=True)

    # The reviewer must still be able to work on what already arrived.
    assert response_.status_code == 200
    warnings = [m for m in get_messages(response_.wsgi_request)
                if m.level == messages.WARNING]
    assert warnings, 'the failure should be reported, not swallowed'


@pytest.mark.django_db
def test_an_action_post_does_not_trigger_a_pull(settings, reviewer_client, patched_client):
    settings.GOOGLE_FORMS = FORMS
    settings.ADMIN_AUTOSYNC_SECONDS = 60

    reviewer_client.post(URL, {'action': 'approve_registrations',
                               '_selected_action': []}, follow=True)

    assert patched_client.listed == []


@pytest.mark.django_db
def test_sync_now_ignores_the_throttle(settings, reviewer_client, patched_client):
    settings.GOOGLE_FORMS = FORMS
    settings.ADMIN_AUTOSYNC_SECONDS = 60
    SyncCursor.objects.create(form_id='form-new', last_run_at=timezone.now())

    reviewer_client.get(SYNC_NOW, follow=True)

    assert patched_client.listed != []


@pytest.mark.django_db
def test_sync_now_needs_change_permission(client, db, patched_client, settings):
    settings.GOOGLE_FORMS = FORMS
    client.force_login(User.objects.create_user('nobody', password='pw'))

    assert client.get(SYNC_NOW).status_code in (302, 403)
    assert patched_client.listed == []


@pytest.mark.django_db
def test_sync_now_refuses_a_staff_user_without_change_permission(
        client, db, patched_client, settings):
    settings.GOOGLE_FORMS = FORMS
    viewer = User.objects.create_user('viewer', password='pw', is_staff=True)
    viewer.user_permissions.add(
        Permission.objects.get(codename='view_registration'))
    client.force_login(viewer)

    response = client.get(SYNC_NOW)

    assert response.status_code in (302, 403)
    assert patched_client.listed == [], 'a view-only user must not trigger a sync'


@pytest.mark.django_db
def test_sync_now_reports_a_google_failure(settings, reviewer_client, monkeypatch):
    settings.GOOGLE_FORMS = FORMS
    settings.ADMIN_AUTOSYNC_SECONDS = 60

    def explode():
        raise RuntimeError('credentials are wrong')

    monkeypatch.setattr('registration.admin.build_client', explode)

    response_ = reviewer_client.get(SYNC_NOW, follow=True)

    # The button must still land somewhere useful, not a broken redirect.
    assert response_.status_code == 200
    warnings = [m for m in get_messages(response_.wsgi_request)
                if m.level == messages.WARNING]
    assert warnings, 'the failure should be reported, not swallowed'
