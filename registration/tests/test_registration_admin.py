import pytest
from django.contrib.auth.models import Group, User
from django.utils import timezone

from registration.admin import GOOGLE_FIELDS
from registration.models import REVIEWERS_GROUP, Registration


@pytest.fixture
def reviewer_client(client, db):
    reviewer = User.objects.create_user('rev', password='pw', is_staff=True)
    reviewer.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
    client.force_login(reviewer)
    client.reviewer = reviewer
    return client


@pytest.fixture
def pending():
    return Registration.objects.create(
        form_id='form-new', response_id='r1', submitted_at=timezone.now(),
        kind=Registration.Kind.NEW, raw_response={},
        applicant_name='Nguyen Van A', email='a@example.com',
        vnoj_username='truc', workplace='THPT Chuyen Alpha',
        organization_type=Registration.OrganizationType.SCHOOL,
        proof_files=[{'file_id': 'd1', 'name': 'cccd.jpg', 'path': 'proof/abc.jpg'}],
    )


@pytest.mark.django_db
def test_a_reviewer_can_open_the_list(reviewer_client, pending):
    response = reviewer_client.get('/admin/registration/registration/')

    assert response.status_code == 200
    assert b'truc' in response.content
    assert b'THPT Chuyen Alpha' in response.content


@pytest.mark.django_db
def test_a_reviewer_can_open_the_detail_page(reviewer_client, pending):
    response = reviewer_client.get('/admin/registration/registration/%d/change/' % pending.pk)

    assert response.status_code == 200
    assert b'cccd.jpg' in response.content


@pytest.mark.django_db
def test_google_sourced_fields_are_read_only(reviewer_client, pending):
    response = reviewer_client.get('/admin/registration/registration/%d/change/' % pending.pk)
    content = response.content.decode()

    # Everything the applicant submitted is a record, not an editable field.
    for field in GOOGLE_FIELDS:
        assert 'name="%s"' % field not in content, '%s should be read-only' % field
    # The reviewer's own two fields stay writable.
    assert 'name="review_note"' in content
    assert 'name="name"' in content


@pytest.mark.django_db
def test_a_reviewer_cannot_add_a_registration(reviewer_client):
    assert reviewer_client.get('/admin/registration/registration/add/').status_code == 403


@pytest.mark.django_db
def test_a_reviewer_cannot_delete_a_registration(reviewer_client, pending):
    response = reviewer_client.post(
        '/admin/registration/registration/%d/delete/' % pending.pk, {'post': 'yes'})

    assert response.status_code == 403
    assert Registration.objects.filter(pk=pending.pk).exists()


@pytest.mark.django_db
def test_a_superuser_can_delete_a_registration(admin_client, pending):
    admin_client.post('/admin/registration/registration/%d/delete/' % pending.pk,
                      {'post': 'yes'})

    assert not Registration.objects.filter(pk=pending.pk).exists()


@pytest.mark.django_db
def test_the_proof_link_points_at_the_protected_view(reviewer_client, pending):
    response = reviewer_client.get('/admin/registration/registration/%d/change/' % pending.pk)

    assert ('/proof/%d/0' % pending.pk).encode() in response.content


@pytest.mark.django_db
def test_a_failed_proof_download_shows_the_drive_link(reviewer_client, pending):
    pending.proof_files = [{'file_id': 'd1', 'name': 'cccd.jpg',
                            'url': 'https://drive.google.com/file/d/d1/view',
                            'error': 'boom'}]
    pending.save()

    response = reviewer_client.get('/admin/registration/registration/%d/change/' % pending.pk)

    assert b'drive.google.com/file/d/d1/view' in response.content


@pytest.mark.django_db
def test_the_list_can_be_filtered_by_state(reviewer_client, pending):
    Registration.objects.create(
        form_id='form-new', response_id='r2', submitted_at=timezone.now(),
        kind=Registration.Kind.NEW, raw_response={},
        applicant_name='Tran Thi B', email='b@example.com',
        vnoj_username='other', workplace='THPT Beta',
        organization_type=Registration.OrganizationType.SCHOOL,
        state=Registration.State.APPROVED,
    )

    response = reviewer_client.get('/admin/registration/registration/?state__exact=pending')

    assert response.status_code == 200
    assert b'truc' in response.content
    assert b'other' not in response.content


@pytest.mark.django_db
def test_the_list_can_be_searched_by_email(reviewer_client, pending):
    assert b'truc' in reviewer_client.get(
        '/admin/registration/registration/?q=a@example.com').content
    assert b'truc' not in reviewer_client.get(
        '/admin/registration/registration/?q=nobody@example.com').content


@pytest.mark.django_db
def test_the_list_can_be_searched_by_vnoj_account(reviewer_client, pending):
    # The judge account is how a reviewer finds an applicant they were asked about.
    assert b'THPT Chuyen Alpha' in reviewer_client.get(
        '/admin/registration/registration/?q=truc').content


@pytest.mark.django_db
def test_a_reviewer_cannot_write_google_sourced_fields_via_post(reviewer_client, pending):
    # Rendering read-only and enforcing read-only are different guarantees:
    # this proves a POST cannot smuggle a change into an applicant's field.
    reviewer_client.post(
        '/admin/registration/registration/%d/change/' % pending.pk,
        {
            'applicant_name': 'HACKED',
            'vnoj_username': 'attacker',
            'name': 'VNOI Truong Alpha',
            'review_note': 'Verified in person, org created.',
        },
    )

    pending.refresh_from_db()
    assert pending.applicant_name == 'Nguyen Van A'
    assert pending.vnoj_username == 'truc'
    assert pending.name == 'VNOI Truong Alpha'
    assert pending.review_note == 'Verified in person, org created.'
