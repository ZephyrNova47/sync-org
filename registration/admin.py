from django import forms
from django.contrib import admin, messages
from django.contrib.admin import helpers
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import Group
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

from registration.models import REVIEWERS_GROUP, Registration, Reviewer, SyncCursor

# Reviewers are created through ReviewerAdmin, which constrains what they get.
# The raw Group admin would let someone hand out permissions by hand.
# This guard only works because 'django.contrib.auth' precedes 'registration'
# in INSTALLED_APPS (orgreg/settings.py), so Group is already registered by
# the time this module runs. Reorder INSTALLED_APPS and this silently becomes
# a no-op, and the raw Group admin quietly comes back.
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


class RejectForm(forms.Form):
    """A rejection without a reason is useless to whoever has to act on it."""

    review_note = forms.CharField(
        label=_('Reason for rejection'), widget=forms.Textarea(attrs={'rows': 4}),
        required=True,
        help_text=_('Recorded on the registration. Say what was wrong with it.'),
    )


@admin.register(Registration)
class RegistrationAdmin(admin.ModelAdmin):
    """The review queue. Everything Google supplied is read-only: a reviewer
    records a decision, they do not edit what somebody submitted."""

    actions = ('approve_registrations', 'reject_registrations')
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

    @admin.action(permissions=['change'], description=_('Approve the selected registrations'))
    def approve_registrations(self, request, queryset):
        approved = sum(1 for r in queryset if r.approve(request.user))
        skipped = queryset.count() - approved

        self.message_user(request, _('Approved %d registration(s).') % approved,
                          messages.SUCCESS)
        if skipped:
            self.message_user(
                request,
                _('Left %d alone because they had already been reviewed.') % skipped,
                messages.WARNING)

    @admin.action(permissions=['change'], description=_('Reject the selected registrations'))
    def reject_registrations(self, request, queryset):
        if request.POST.get('confirmed'):
            form = RejectForm(request.POST)
            if form.is_valid():
                note = form.cleaned_data['review_note']
                rejected = sum(1 for r in queryset if r.reject(request.user, note))
                skipped = queryset.count() - rejected

                self.message_user(request, _('Rejected %d registration(s).') % rejected,
                                  messages.SUCCESS)
                if skipped:
                    self.message_user(
                        request,
                        _('Left %d alone because they had already been reviewed.') % skipped,
                        messages.WARNING)
                return None
        else:
            form = RejectForm()

        return TemplateResponse(
            request, 'admin/registration/registration/reject_confirmation.html', {
                **self.admin_site.each_context(request),
                'title': _('Reject registrations'),
                'queryset': queryset,
                'form': form,
                'action_checkbox_name': helpers.ACTION_CHECKBOX_NAME,
            })


admin.site.site_header = _('Organization registrations')
admin.site.site_title = _('Organization registrations')
admin.site.index_title = _('Review queue')


@admin.register(SyncCursor)
class SyncCursorAdmin(admin.ModelAdmin):
    """Visible so an operator can see whether the sync is healthy. Read-only:
    editing a watermark by hand is a way to lose responses, not a feature."""

    list_display = ('form_id', 'last_synced_at', 'last_run_at', 'has_error')
    readonly_fields = ('form_id', 'last_synced_at', 'last_run_at', 'last_error')

    @admin.display(boolean=True, description=_('errored'))
    def has_error(self, obj):
        return bool(obj.last_error)

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser
