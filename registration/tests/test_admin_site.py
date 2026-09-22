import pytest
from django.contrib.auth.models import Group, User

from registration.models import REVIEWERS_GROUP, SyncCursor


@pytest.mark.django_db
def test_the_admin_index_is_branded(admin_client):
    content = admin_client.get('/admin/').content

    # index_title, which nothing else on the page produces.
    assert b'Review queue' in content
    # And the Django default is gone, proving site_header/site_title took effect.
    assert b'Django site admin' not in content


@pytest.mark.django_db
def test_a_superuser_can_see_the_sync_cursors(admin_client):
    SyncCursor.objects.create(form_id='form-new')
    assert admin_client.get('/admin/registration/synccursor/').status_code == 200


@pytest.mark.django_db
def test_a_reviewer_cannot_see_the_sync_cursors(client):
    reviewer = User.objects.create_user('rev', password='pw', is_staff=True)
    reviewer.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
    client.force_login(reviewer)

    assert client.get('/admin/registration/synccursor/').status_code == 403


@pytest.mark.django_db
def test_sync_cursors_cannot_be_edited_by_hand(admin_client):
    SyncCursor.objects.create(form_id='form-new')

    assert admin_client.get('/admin/registration/synccursor/add/').status_code == 403
