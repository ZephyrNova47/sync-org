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


@pytest.mark.django_db
def test_an_html_extension_is_served_as_an_octet_stream_attachment(
        admin_client, registration_with_proof, tmp_path):
    # Regression test: an applicant-named "evil.html" must never be served
    # inline, or a reviewer opening it renders attacker-controlled script in
    # their authenticated staff session.
    (tmp_path / 'proof' / 'evil.html').write_bytes(b'<script>alert(1)</script>')
    registration_with_proof.proof_files = [
        {'file_id': 'x', 'name': 'evil.html', 'path': 'proof/evil.html'}]
    registration_with_proof.save()

    response = admin_client.get(proof_url(registration_with_proof))

    assert response.status_code == 200
    assert response['Content-Type'] == 'application/octet-stream'
    assert response['Content-Disposition'].startswith('attachment')


@pytest.mark.django_db
def test_a_jpg_is_served_inline_with_the_image_content_type(admin_client, registration_with_proof):
    response = admin_client.get(proof_url(registration_with_proof))

    assert response.status_code == 200
    assert response['Content-Type'] == 'image/jpeg'
    assert response['Content-Disposition'].startswith('inline')


@pytest.mark.django_db
def test_nosniff_is_set_on_both_inline_and_attachment_responses(
        admin_client, registration_with_proof, tmp_path):
    (tmp_path / 'proof' / 'evil.html').write_bytes(b'<script>alert(1)</script>')
    registration_with_proof.proof_files = [
        {'file_id': 'x', 'name': 'evil.html', 'path': 'proof/evil.html'},
        {'file_id': 'y', 'name': 'cccd.jpg', 'path': 'proof/abc.jpg'},
    ]
    registration_with_proof.save()

    attachment_response = admin_client.get(proof_url(registration_with_proof, 0))
    inline_response = admin_client.get(proof_url(registration_with_proof, 1))

    assert attachment_response['X-Content-Type-Options'] == 'nosniff'
    assert inline_response['X-Content-Type-Options'] == 'nosniff'


@pytest.mark.django_db
def test_a_name_with_a_newline_and_a_quote_does_not_break_the_header(admin_client, registration_with_proof):
    registration_with_proof.proof_files = [
        {'file_id': 'x', 'name': 'evil"\n.jpg', 'path': 'proof/abc.jpg'}]
    registration_with_proof.save()

    response = admin_client.get(proof_url(registration_with_proof))

    assert response.status_code == 200
    disposition = response['Content-Disposition']
    assert '\n' not in disposition
    assert '\r' not in disposition
    assert disposition.count('"') == 2


@pytest.mark.django_db
def test_a_name_get_valid_filename_rejects_falls_back_to_proof(admin_client, registration_with_proof):
    # get_valid_filename('!!!') raises SuspiciousFileOperation on Django 4.2
    # because nothing survives sanitization; the view must fall back rather
    # than 500.
    registration_with_proof.proof_files = [
        {'file_id': 'x', 'name': '!!!', 'path': 'proof/abc.jpg'}]
    registration_with_proof.save()

    response = admin_client.get(proof_url(registration_with_proof))

    assert response.status_code == 200
    assert response['Content-Disposition'] == 'inline; filename="proof"'
