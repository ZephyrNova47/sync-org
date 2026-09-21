from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import Group

from registration.models import REVIEWERS_GROUP, Reviewer

# Reviewers are created through ReviewerAdmin, which constrains what they get.
# The raw Group admin would let someone hand out permissions by hand.
if admin.site.is_registered(Group):
    admin.site.unregister(Group)


@admin.register(Reviewer)
class ReviewerAdmin(UserAdmin):
    """Create a reviewer with a username and a password. Everything else is set
    for them, so nobody has to know which permissions are the right ones."""

    list_display = ('username', 'email', 'is_active', 'last_login')
    list_filter = ('is_active',)
    fieldsets = (
        (None, {'fields': ('username', 'password')}),
        ('Personal info', {'fields': ('first_name', 'last_name', 'email')}),
        ('Access', {'fields': ('is_active',)}),
    )
    add_fieldsets = (
        (None, {'classes': ('wide',), 'fields': ('username', 'password1', 'password2')}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).filter(groups__name=REVIEWERS_GROUP)

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def save_model(self, request, obj, form, change):
        obj.is_staff = True
        obj.is_superuser = False
        super().save_model(request, obj, form, change)
        obj.groups.add(Group.objects.get(name=REVIEWERS_GROUP))
