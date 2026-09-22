import pytest
from django.contrib import messages
from django.contrib.auth.models import Group, User
from django.contrib.messages import get_messages
from django.utils import timezone

from registration.models import REVIEWERS_GROUP, Registration

URL = '/admin/registration/registration/'


@pytest.fixture
def reviewer_client(client, db):
    reviewer = User.objects.create_user('rev', password='pw', is_staff=True)
    reviewer.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
    client.force_login(reviewer)
    client.reviewer = reviewer
    return client


def make(response_id, state=Registration.State.PENDING):
    return Registration.objects.create(
        form_id='form-new', response_id=response_id, submitted_at=timezone.now(),
        kind=Registration.Kind.NEW, raw_response={}, name='Alpha', state=state)


@pytest.mark.django_db
def test_approve_marks_the_rows_and_records_the_reviewer(reviewer_client):
    first, second = make('r1'), make('r2')

    reviewer_client.post(URL, {'action': 'approve_registrations',
                               '_selected_action': [first.pk, second.pk]}, follow=True)

    first.refresh_from_db()
    assert first.state == Registration.State.APPROVED
    assert first.reviewer == reviewer_client.reviewer
    assert first.reviewed_at is not None
    second.refresh_from_db()
    assert second.state == Registration.State.APPROVED


@pytest.mark.django_db
def test_approve_leaves_an_already_reviewed_row_alone(reviewer_client):
    other = User.objects.create_user('other')
    done = make('r1')
    done.reject(other, 'no')

    reviewer_client.post(URL, {'action': 'approve_registrations',
                               '_selected_action': [done.pk]}, follow=True)

    done.refresh_from_db()
    assert done.state == Registration.State.REJECTED
    assert done.reviewer == other


@pytest.mark.django_db
def test_reject_first_shows_a_confirmation_page_asking_for_a_note(reviewer_client):
    target = make('r1')

    response = reviewer_client.post(URL, {'action': 'reject_registrations',
                                          '_selected_action': [target.pk]})

    assert response.status_code == 200
    assert b'review_note' in response.content
    target.refresh_from_db()
    assert target.state == Registration.State.PENDING


@pytest.mark.django_db
def test_reject_applies_the_note_once_confirmed(reviewer_client):
    target = make('r1')

    reviewer_client.post(URL, {'action': 'reject_registrations',
                               '_selected_action': [target.pk],
                               'confirmed': '1',
                               'review_note': 'proof unreadable'}, follow=True)

    target.refresh_from_db()
    assert target.state == Registration.State.REJECTED
    assert target.review_note == 'proof unreadable'
    assert target.reviewer == reviewer_client.reviewer


@pytest.mark.django_db
def test_reject_refuses_an_empty_note(reviewer_client):
    target = make('r1')

    response = reviewer_client.post(URL, {'action': 'reject_registrations',
                                          '_selected_action': [target.pk],
                                          'confirmed': '1', 'review_note': ''})

    assert response.status_code == 200
    target.refresh_from_db()
    assert target.state == Registration.State.PENDING


@pytest.mark.django_db
def test_approve_stores_an_empty_note(reviewer_client):
    target = make('r1')

    reviewer_client.post(URL, {'action': 'approve_registrations',
                               '_selected_action': [target.pk]}, follow=True)

    target.refresh_from_db()
    assert target.review_note == ''


@pytest.mark.django_db
def test_approve_reports_the_skipped_count_for_a_mixed_selection(reviewer_client):
    other = User.objects.create_user('other')
    pending = make('r1')
    done = make('r2')
    done.reject(other, 'no')

    response = reviewer_client.post(URL, {'action': 'approve_registrations',
                                          '_selected_action': [pending.pk, done.pk]},
                                    follow=True)

    pending.refresh_from_db()
    assert pending.state == Registration.State.APPROVED
    done.refresh_from_db()
    assert done.state == Registration.State.REJECTED
    assert done.reviewer == other

    warnings = [m for m in get_messages(response.wsgi_request) if m.level == messages.WARNING]
    assert len(warnings) == 1
    assert '1' in str(warnings[0])


@pytest.mark.django_db
def test_reject_reports_the_skipped_count_for_a_mixed_selection(reviewer_client):
    other = User.objects.create_user('other')
    pending = make('r1')
    done = make('r2')
    done.approve(other)

    response = reviewer_client.post(URL, {'action': 'reject_registrations',
                                          '_selected_action': [pending.pk, done.pk],
                                          'confirmed': '1',
                                          'review_note': 'proof unreadable'},
                                    follow=True)

    pending.refresh_from_db()
    assert pending.state == Registration.State.REJECTED
    done.refresh_from_db()
    assert done.state == Registration.State.APPROVED
    assert done.reviewer == other

    warnings = [m for m in get_messages(response.wsgi_request) if m.level == messages.WARNING]
    assert len(warnings) == 1
    assert '1' in str(warnings[0])
