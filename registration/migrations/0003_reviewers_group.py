from django.db import migrations

REVIEWERS_GROUP = 'Reviewers'
PERMISSIONS = ['view_registration', 'change_registration']


def create_reviewers_group(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    ContentType = apps.get_model('contenttypes', 'ContentType')

    content_type, _ = ContentType.objects.get_or_create(
        app_label='registration', model='registration')
    group, _ = Group.objects.get_or_create(name=REVIEWERS_GROUP)

    permissions = [
        Permission.objects.get_or_create(
            codename=codename, content_type=content_type,
            defaults={'name': codename.replace('_', ' ').capitalize()},
        )[0]
        for codename in PERMISSIONS
    ]
    group.permissions.set(permissions)


def delete_reviewers_group(apps, schema_editor):
    apps.get_model('auth', 'Group').objects.filter(name=REVIEWERS_GROUP).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('registration', '0002_alter_registration_proof_files'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [
        migrations.CreateModel(
            name='Reviewer',
            fields=[],
            options={'proxy': True, 'verbose_name': 'reviewer',
                     'verbose_name_plural': 'reviewers'},
            bases=('auth.user',),
        ),
        migrations.RunPython(create_reviewers_group, delete_reviewers_group),
    ]
