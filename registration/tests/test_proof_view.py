import pytest
from django.contrib.auth.models import Group, User
from django.urls import reverse
from django.utils import timezone

from registration.models import REVIEWERS_GROUP, Registration


@pytest.fixture
def registration_with_proof(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    (tmp_path / 'proof').mkdir()
    (tmp_path / 'proof' / 'abc.jpg').write_bytes(b'JPEGDATA')
    return Registration.objects.create(
        form_id='form-new', response_id='r1', submitted_at=timezone.now(),
        kind=Registration.Kind.NEW, raw_response={},
        proof_files=[{'file_id': 'drive-1', 'name': 'cccd.jpg', 'path': 'proof/abc.jpg'}],
    )


def proof_url(registration, index=0):
    return reverse('proof_file', args=(registration.pk, index))


@pytest.mark.django_db
def test_a_reviewer_can_read_a_proof_file(client, registration_with_proof):
    reviewer = User.objects.create_user('rev', password='pw', is_staff=True)
    reviewer.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
    client.force_login(reviewer)

    response = client.get(proof_url(registration_with_proof))

    assert response.status_code == 200
    assert b''.join(response.streaming_content) == b'JPEGDATA'


@pytest.mark.django_db
def test_an_anonymous_request_is_refused(client, registration_with_proof):
    response = client.get(proof_url(registration_with_proof))
    assert response.status_code in (302, 403)
    assert b'JPEGDATA' not in response.content


@pytest.mark.django_db
def test_a_signed_in_non_staff_user_is_refused(client, registration_with_proof):
    client.force_login(User.objects.create_user('nobody', password='pw'))

    response = client.get(proof_url(registration_with_proof))

    assert response.status_code in (302, 403)


@pytest.mark.django_db
def test_an_index_out_of_range_is_a_404(admin_client, registration_with_proof):
    assert admin_client.get(proof_url(registration_with_proof, 9)).status_code == 404


@pytest.mark.django_db
def test_an_entry_that_was_never_downloaded_is_a_404(admin_client, registration_with_proof):
    registration_with_proof.proof_files = [
        {'file_id': 'drive-1', 'name': 'cccd.jpg',
         'url': 'https://drive.google.com/file/d/drive-1/view', 'error': 'boom'}]
    registration_with_proof.save()

    assert admin_client.get(proof_url(registration_with_proof)).status_code == 404


@pytest.mark.django_db
def test_a_path_outside_the_proof_directory_is_refused(admin_client, registration_with_proof):
    registration_with_proof.proof_files = [
        {'file_id': 'x', 'name': 'x', 'path': '../../etc/passwd'}]
    registration_with_proof.save()

    assert admin_client.get(proof_url(registration_with_proof)).status_code == 404
