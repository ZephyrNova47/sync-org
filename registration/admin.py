from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import Group
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

from registration.models import REVIEWERS_GROUP, Registration, Reviewer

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


# Everything Google supplied. `name` is deliberately NOT here: since Task 14 it
# is a reviewer-entered note recording which organization they created in the
# judge, so it must stay editable.
GOOGLE_FIELDS = (
    'form_id', 'response_id', 'submitted_at', 'kind', 'about', 'reason',
    'organization_name', 'applicant_name', 'facebook', 'email', 'vnoj_username',
    'workplace', 'organization_type', 'codeforces', 'commitment', 'raw_response',
)


@admin.register(Registration)
class RegistrationAdmin(admin.ModelAdmin):
    """The review queue. Everything Google supplied is read-only: a reviewer
    records a decision, they do not edit what somebody submitted."""

    list_display = ('submitted_at', 'applicant_name', 'vnoj_username', 'workplace',
                    'organization_type', 'state', 'reviewer')
    list_filter = ('state', 'organization_type', 'kind', 'submitted_at')
    search_fields = ('applicant_name', 'email', 'vnoj_username', 'workplace',
                     'organization_name', 'name')
    date_hierarchy = 'submitted_at'
    ordering = ('-submitted_at',)
    list_select_related = ('reviewer',)

    readonly_fields = GOOGLE_FIELDS + ('proof_links', 'state', 'reviewer', 'reviewed_at')
    fieldsets = (
        (_('Applicant'), {'fields': ('applicant_name', 'email', 'facebook',
                                     'vnoj_username', 'codeforces')}),
        (_('Application'), {'fields': ('kind', 'organization_type', 'workplace',
                                       'organization_name', 'about', 'reason',
                                       'commitment')}),
        (_('Proof'), {'fields': ('proof_links',)}),
        # `name` and `review_note` are the only writable fields: the decision, and
        # a record of which organization was created in the judge for it.
        (_('Review'), {'fields': ('state', 'reviewer', 'reviewed_at', 'name',
                                  'review_note')}),
        (_('Provenance'), {'classes': ('collapse',),
                           'fields': ('form_id', 'response_id', 'submitted_at',
                                      'raw_response')}),
    )

    @admin.display(description=_('proof files'))
    def proof_links(self, obj):
        if not obj.proof_files:
            return _('No files were uploaded.')

        rows = []
        for index, entry in enumerate(obj.proof_files):
            name = entry.get('name', entry.get('file_id', '?'))
            if entry.get('path'):
                rows.append(format_html(
                    '<a href="{}" target="_blank" rel="noopener">{}</a>',
                    reverse('proof_file', args=(obj.pk, index)), name))
            else:
                # The download failed. Offer the Drive link so review is not blocked.
                rows.append(format_html(
                    '<a href="{}" target="_blank" rel="noopener">{}</a> '
                    '<span style="color:#b00">({})</span>',
                    entry.get('url', ''), name, entry.get('error', 'not downloaded')))
        return mark_safe('<br>'.join(rows))

    def has_add_permission(self, request):
        # Rows come from Google only.
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser
