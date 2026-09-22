import pytest
from django.contrib.auth.models import User
from django.db import IntegrityError
from django.utils import timezone

from registration.models import Registration, SyncCursor


def make_registration(**kwargs):
    defaults = dict(
        form_id='form-new', response_id='resp-1',
        submitted_at=timezone.now(), raw_response={},
        kind=Registration.Kind.NEW, name='Test Org',
    )
    defaults.update(kwargs)
    return Registration.objects.create(**defaults)


@pytest.mark.django_db
def test_new_registration_starts_pending():
    assert make_registration().state == Registration.State.PENDING


@pytest.mark.django_db
def test_response_id_is_unique():
    make_registration(response_id='dup')
    with pytest.raises(IntegrityError):
        make_registration(response_id='dup')


@pytest.mark.django_db
def test_approve_records_reviewer_and_time():
    reviewer = User.objects.create_user('rev')
    registration = make_registration()

    assert registration.approve(reviewer, 'looks good') is True

    registration.refresh_from_db()
    assert registration.state == Registration.State.APPROVED
    assert registration.reviewer == reviewer
    assert registration.review_note == 'looks good'
    assert registration.reviewed_at is not None


@pytest.mark.django_db
def test_reject_records_note():
    reviewer = User.objects.create_user('rev')
    registration = make_registration()

    assert registration.reject(reviewer, 'proof unreadable') is True

    registration.refresh_from_db()
    assert registration.state == Registration.State.REJECTED
    assert registration.review_note == 'proof unreadable'


@pytest.mark.django_db
def test_approving_a_reviewed_registration_changes_nothing():
    first = User.objects.create_user('first')
    second = User.objects.create_user('second')
    registration = make_registration()
    registration.approve(first, 'yes')

    assert registration.reject(second, 'no') is False

    registration.refresh_from_db()
    assert registration.state == Registration.State.APPROVED
    assert registration.reviewer == first
    assert registration.review_note == 'yes'


@pytest.mark.django_db
def test_str_uses_the_organization_label_when_present():
    registration = make_registration(kind=Registration.Kind.NEW, name='Alpha Org',
                                     applicant_name='Nguyen Van A')

    assert str(registration) == 'Alpha Org — Nguyen Van A'


@pytest.mark.django_db
def test_str_falls_back_to_applicant_and_vnoj_account_when_unnamed():
    # Every pending kind=new row has an empty organization_label (`name` is
    # reviewer-entered, filled in only on approval). This string is what a
    # reviewer sees listed on the reject confirmation page, so it must
    # identify the applicant, not read as a generic "(unnamed)".
    registration = make_registration(kind=Registration.Kind.NEW, name='',
                                     applicant_name='Nguyen Van A', vnoj_username='truc')

    assert str(registration) == 'Nguyen Van A (truc)'


@pytest.mark.django_db
def test_str_falls_back_to_applicant_name_alone_without_a_vnoj_account():
    registration = make_registration(kind=Registration.Kind.NEW, name='',
                                     applicant_name='Nguyen Van A', vnoj_username='')

    assert str(registration) == 'Nguyen Van A'


@pytest.mark.django_db
def test_organization_label_uses_the_field_matching_the_kind():
    new = make_registration(response_id='a', kind=Registration.Kind.NEW, name='Alpha')
    kyc = make_registration(response_id='b', kind=Registration.Kind.KYC,
                            name='', organization_name='Beta')

    assert new.organization_label == 'Alpha'
    assert kyc.organization_label == 'Beta'


@pytest.mark.django_db
def test_sync_cursor_is_keyed_by_form_id():
    cursor = SyncCursor.objects.create(form_id='form-new')
    assert cursor.pk == 'form-new'
    assert cursor.last_synced_at is None


@pytest.mark.django_db
def test_registration_carries_the_fields_the_real_form_collects():
    registration = make_registration(
        vnoj_username='truc', workplace='THPT Chuyen',
        organization_type=Registration.OrganizationType.SCHOOL,
        codeforces='tourist', commitment='Co',
    )

    registration.refresh_from_db()
    assert registration.vnoj_username == 'truc'
    assert registration.workplace == 'THPT Chuyen'
    assert registration.organization_type == 'school'
    assert registration.codeforces == 'tourist'
    assert registration.commitment == 'Co'


@pytest.mark.django_db
def test_fields_the_form_never_collects_are_gone():
    names = {f.name for f in Registration._meta.get_fields()}
    assert {'slug', 'short_name', 'phone'}.isdisjoint(names)
