import pytest
from django.contrib.auth.models import Group, Permission, User
from django.utils import timezone

from registration.models import REVIEWERS_GROUP, Registration


def make(response_id='r1', state=Registration.State.PENDING):
    return Registration.objects.create(
        form_id='form-new', response_id=response_id, submitted_at=timezone.now(),
        kind=Registration.Kind.NEW, raw_response={}, applicant_name='Nguyen Van A',
        vnoj_username='truc', state=state)


def url(registration):
    return '/admin/registration/registration/%d/change/' % registration.pk


@pytest.fixture
def reviewer_client(client, db):
    reviewer = User.objects.create_user('rev', password='pw', is_staff=True)
    reviewer.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
    client.force_login(reviewer)
    client.reviewer = reviewer
    return client


@pytest.mark.django_db
def test_the_buttons_appear_on_a_pending_registration(reviewer_client):
    content = reviewer_client.get(url(make())).content

    assert b'_approve' in content
    assert b'_reject' in content


@pytest.mark.django_db
def test_the_buttons_are_absent_once_decided(reviewer_client):
    decided = make(state=Registration.State.APPROVED)

    content = reviewer_client.get(url(decided)).content

    assert b'_approve' not in content
    assert b'_reject' not in content


@pytest.mark.django_db
def test_approve_decides_and_keeps_what_was_typed(reviewer_client):
    pending = make()

    reviewer_client.post(url(pending), {'_approve': '1', 'review_note': 'looks fine',
                                        'name': 'Alpha Club'}, follow=True)

    pending.refresh_from_db()
    assert pending.state == Registration.State.APPROVED
    assert pending.reviewer == reviewer_client.reviewer
    assert pending.reviewed_at is not None
    assert pending.review_note == 'looks fine'
    assert pending.name == 'Alpha Club'


@pytest.mark.django_db
def test_reject_records_the_typed_reason(reviewer_client):
    pending = make()

    reviewer_client.post(url(pending), {'_reject': '1',
                                        'review_note': 'proof unreadable',
                                        'name': ''}, follow=True)

    pending.refresh_from_db()
    assert pending.state == Registration.State.REJECTED
    assert pending.review_note == 'proof unreadable'


@pytest.mark.django_db
def test_reject_without_a_reason_leaves_it_pending(reviewer_client):
    pending = make()

    response = reviewer_client.post(url(pending), {'_reject': '1', 'review_note': '',
                                                   'name': ''}, follow=True)

    pending.refresh_from_db()
    assert pending.state == Registration.State.PENDING
    assert b'reason' in response.content.lower()


@pytest.mark.django_db
def test_a_crafted_approve_cannot_overturn_a_decision(reviewer_client):
    other = User.objects.create_user('other')
    decided = make()
    decided.reject(other, 'no')

    reviewer_client.post(url(decided), {'_approve': '1', 'review_note': 'no',
                                        'name': ''}, follow=True)

    decided.refresh_from_db()
    assert decided.state == Registration.State.REJECTED
    assert decided.reviewer == other


@pytest.mark.django_db
def test_a_view_only_reviewer_cannot_decide(client, db):
    viewer = User.objects.create_user('viewer', password='pw', is_staff=True)
    viewer.user_permissions.add(Permission.objects.get(codename='view_registration'))
    client.force_login(viewer)
    pending = make()

    client.post(url(pending), {'_approve': '1', 'review_note': '', 'name': ''})

    pending.refresh_from_db()
    assert pending.state == Registration.State.PENDING


@pytest.mark.django_db
def test_plain_save_still_just_saves(reviewer_client):
    pending = make()

    reviewer_client.post(url(pending), {'_save': '1', 'review_note': 'thinking',
                                        'name': ''}, follow=True)

    pending.refresh_from_db()
    assert pending.state == Registration.State.PENDING
    assert pending.review_note == 'thinking'
