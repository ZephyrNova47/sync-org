import logging

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin import helpers
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.db.models import Max
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

from registration.google import build_client
from registration.models import REVIEWERS_GROUP, Registration, Reviewer, SyncCursor
from registration.sync import sync_all

logger = logging.getLogger(__name__)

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

    def response_change(self, request, obj):
        """Act on the Approve / Reject buttons on the change page.

        Django has already saved the form by the time this runs, so whatever the
        reviewer typed into review_note and name is on `obj` — that is the note
        the decision records.
        """
        decision = '_approve' if '_approve' in request.POST else (
            '_reject' if '_reject' in request.POST else None)
        if decision is None:
            return super().response_change(request, obj)

        if not self.has_change_permission(request, obj):
            raise PermissionDenied

        if decision == '_reject' and not obj.review_note.strip():
            self.message_user(request, _('Give a reason before rejecting.'),
                              messages.ERROR)
            return redirect(request.path)

        done = (obj.approve(request.user, obj.review_note) if decision == '_approve'
                else obj.reject(request.user, obj.review_note))

        if done:
            self.message_user(request, _('Registration %(state)s.') % {
                'state': obj.get_state_display().lower()}, messages.SUCCESS)
        else:
            self.message_user(request, _('Already reviewed — left unchanged.'),
                              messages.WARNING)

        return redirect('admin:registration_registration_changelist')

    def get_urls(self):
        return [
            path('sync-now/', self.admin_site.admin_view(self.sync_now_view),
                 name='registration_registration_sync_now'),
        ] + super().get_urls()

    def changelist_view(self, request, extra_context=None):
        # Only on a plain page view: an action POST re-renders the changelist,
        # and syncing there would delay every approve and reject.
        if request.method == 'GET':
            self._autosync(request)
        return super().changelist_view(request, extra_context)

    def _autosync(self, request):
        seconds = settings.ADMIN_AUTOSYNC_SECONDS
        if not seconds or not settings.GOOGLE_FORMS:
            return
        if not self.has_change_permission(request):
            return
        newest = SyncCursor.objects.aggregate(Max('last_run_at'))['last_run_at__max']
        if newest and (timezone.now() - newest).total_seconds() < seconds:
            return
        self._sync(request)

    def sync_now_view(self, request):
        if not self.has_change_permission(request):
            raise PermissionDenied
        self._sync(request)
        return redirect('admin:registration_registration_changelist')

    def _sync(self, request):
        """Pull from Google, reporting the outcome as admin messages.

        Never raises: a reviewer must still be able to work on what already
        arrived when Google is unreachable.
        """
        try:
            results = sync_all(build_client())
        except Exception as error:
            logger.exception('Sync from the admin failed')
            self.message_user(
                request, _('Could not pull from Google: %s') % error, messages.WARNING)
            return

        created = sum(r.created for r in results)
        updated = sum(r.updated for r in results)
        failed = sum(r.failed for r in results)

        if created or updated:
            self.message_user(request, _('Pulled %(created)d new and %(updated)d updated '
                                         'registration(s).') % {'created': created,
                                                                'updated': updated},
                              messages.SUCCESS)
        if failed:
            self.message_user(request, _('%d response(s) could not be imported; see the '
                                         'log.') % failed, messages.WARNING)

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
