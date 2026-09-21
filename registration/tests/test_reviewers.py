import pytest
from django.contrib.auth.models import Group, User

from registration.models import REVIEWERS_GROUP, Reviewer


@pytest.mark.django_db
def test_reviewers_group_exists_with_exactly_two_permissions():
    group = Group.objects.get(name=REVIEWERS_GROUP)
    codenames = set(group.permissions.values_list('codename', flat=True))
    assert codenames == {'view_registration', 'change_registration'}


@pytest.mark.django_db
def test_reviewers_group_grants_no_user_management():
    group = Group.objects.get(name=REVIEWERS_GROUP)
    assert not group.permissions.filter(content_type__app_label='auth').exists()


@pytest.mark.django_db
def test_saving_a_reviewer_in_the_admin_makes_them_staff_and_joins_the_group(admin_client):
    response = admin_client.post('/admin/registration/reviewer/add/', {
        'username': 'newreviewer',
        'password1': 'a-long-enough-password',
        'password2': 'a-long-enough-password',
    }, follow=True)
    assert response.status_code == 200

    user = User.objects.get(username='newreviewer')
    assert user.is_staff
    assert user.groups.filter(name=REVIEWERS_GROUP).exists()
    assert not user.is_superuser


@pytest.mark.django_db
def test_a_reviewer_cannot_reach_the_reviewers_page(client):
    reviewer = User.objects.create_user('rev', password='pw', is_staff=True)
    reviewer.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
    client.force_login(reviewer)

    assert client.get('/admin/registration/reviewer/').status_code == 403


@pytest.mark.django_db
def test_a_superuser_can_reach_the_reviewers_page(admin_client):
    assert admin_client.get('/admin/registration/reviewer/').status_code == 200


@pytest.mark.django_db
def test_reviewer_proxy_does_not_create_a_second_user_table():
    assert Reviewer._meta.proxy
    assert Reviewer._meta.db_table == User._meta.db_table
