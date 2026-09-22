from django.conf import settings
from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

REVIEWERS_GROUP = 'Reviewers'


class Registration(models.Model):
    """One response to one of the organization Google Forms, plus its review state.

    Google Forms is the source of truth for what the applicant said; every field
    below that came from a response is a local mirror of it and is never
    validated here. This service cannot see the judge's data, so it cannot check
    a slug collision or an applicant's claim — that judgement is the reviewer's.
    """

    class Kind(models.TextChoices):
        NEW = 'new', _('Register a new organization')
        KYC = 'kyc', _('Verify an existing organization')

    class OrganizationType(models.TextChoices):
        PERSONAL = 'personal', _('Personal organization')
        SCHOOL = 'school', _('School organization')

    class State(models.TextChoices):
        PENDING = 'pending', _('Pending')
        APPROVED = 'approved', _('Approved')
        REJECTED = 'rejected', _('Rejected')

    # Provenance.
    form_id = models.CharField(_('form'), max_length=64)
    response_id = models.CharField(_('response ID'), max_length=128, unique=True)
    submitted_at = models.DateTimeField(_('submitted'))
    raw_response = models.JSONField(_('raw response'), default=dict)

    kind = models.CharField(_('kind'), max_length=3, choices=Kind.choices)
    state = models.CharField(_('state'), max_length=8, choices=State.choices,
                             default=State.PENDING, db_index=True)

    # Mapped from the response. Blank is always allowed, by design.
    # Not from the form: the reviewer records here which organization they
    # created in the judge, so the manual follow-up leaves a trace.
    name = models.CharField(_('organization created'), max_length=128, blank=True)
    about = models.TextField(_('organization description'), blank=True)
    reason = models.TextField(_('reason'), blank=True)
    organization_name = models.CharField(_('existing organization'), max_length=128, blank=True)
    applicant_name = models.CharField(_('full name'), max_length=128, blank=True)
    vnoj_username = models.CharField(_('VNOJ account'), max_length=150, blank=True,
                                     help_text=_('The judge account to make an '
                                                 'organization admin on approval.'))
    workplace = models.CharField(_('school or workplace'), max_length=256, blank=True)
    organization_type = models.CharField(_('organization type'), max_length=64, blank=True,
                                         choices=OrganizationType.choices)
    codeforces = models.CharField(_('Codeforces handle'), max_length=64, blank=True)
    commitment = models.TextField(_('commitment'), blank=True)
    facebook = models.CharField(_('Facebook'), max_length=256, blank=True)
    email = models.EmailField(_('email address'), blank=True)
    proof_files = models.JSONField(_('proof'), default=list, blank=True)

    # Review.
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name=_('reviewer'),
                                 null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name='reviewed_registrations')
    reviewed_at = models.DateTimeField(_('review time'), null=True, blank=True)
    review_note = models.TextField(_('review note'), blank=True)

    class Meta:
        ordering = ('-submitted_at',)
        verbose_name = _('registration')
        verbose_name_plural = _('registrations')

    def __str__(self):
        # organization_label is empty for every pending kind=new row (`name`
        # is reviewer-entered, filled in only on approval) — this is exactly
        # what a reviewer sees listed on the reject confirmation page, so it
        # must identify the applicant rather than read as "(unnamed)".
        label = self.organization_label
        if label:
            return '%s — %s' % (label, self.applicant_name)
        if self.vnoj_username:
            return '%s (%s)' % (self.applicant_name, self.vnoj_username)
        return self.applicant_name or _('(no applicant name)')

    @property
    def organization_label(self):
        return self.name if self.kind == self.Kind.NEW else self.organization_name

    @property
    def is_pending(self):
        return self.state == self.State.PENDING

    def _review(self, state, reviewer, note):
        if not self.is_pending:
            return False
        self.state = state
        self.reviewer = reviewer
        self.reviewed_at = timezone.now()
        self.review_note = note
        self.save(update_fields=['state', 'reviewer', 'reviewed_at', 'review_note'])
        return True

    def approve(self, reviewer, note=''):
        """Mark as approved. Returns False and changes nothing if already reviewed."""
        return self._review(self.State.APPROVED, reviewer, note)

    def reject(self, reviewer, note):
        """Mark as rejected. Returns False and changes nothing if already reviewed."""
        return self._review(self.State.REJECTED, reviewer, note)


class SyncCursor(models.Model):
    """Per-form watermark. An optimisation only — deduplication rests on
    Registration.response_id being unique, not on this."""

    form_id = models.CharField(_('form'), max_length=64, primary_key=True)
    last_synced_at = models.DateTimeField(_('synced through'), null=True, blank=True)
    last_run_at = models.DateTimeField(_('last run'), null=True, blank=True)
    last_error = models.TextField(_('last error'), blank=True)

    class Meta:
        verbose_name = _('sync cursor')
        verbose_name_plural = _('sync cursors')

    def __str__(self):
        return self.form_id


class Reviewer(User):
    """A staff account that may review registrations and nothing else.

    A proxy of auth.User so the admin can offer a one-field way to create one
    without exposing the full user form, its permission widgets, or any way for
    a reviewer to grant themselves more.
    """

    class Meta:
        proxy = True
        verbose_name = _('reviewer')
        verbose_name_plural = _('reviewers')
