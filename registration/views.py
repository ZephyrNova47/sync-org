"""Proof uploads are identity documents.

They are stored outside anything the web server serves, and this view is the
only way to read one. A UUID filename is obscurity, not access control, which
is why the check here is a staff session rather than an unguessable URL.
"""

import os

from django.contrib.admin.views.decorators import staff_member_required
from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.utils.text import get_valid_filename

from registration.models import Registration

# The only types we will render inline. Anything else is served as an opaque
# download: the filename comes from the applicant, and an HTML or SVG file
# rendered inline would execute in the reviewer's authenticated session.
INLINE_CONTENT_TYPES = {
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.png': 'image/png',
    '.webp': 'image/webp',
    '.pdf': 'application/pdf',
}


@staff_member_required
def proof_file(request, pk, index):
    registration = get_object_or_404(Registration, pk=pk)

    try:
        entry = registration.proof_files[index]
    except (IndexError, KeyError, TypeError):
        raise Http404('No such proof file.')

    relative = entry.get('path')
    if not relative:
        # The download failed; the admin page shows the Drive link instead.
        raise Http404('This proof file was never downloaded.')

    root = os.path.realpath(os.path.join(settings.MEDIA_ROOT, settings.PROOF_DIR))
    absolute = os.path.realpath(os.path.join(settings.MEDIA_ROOT, relative))
    if not absolute.startswith(root + os.sep) or not os.path.isfile(absolute):
        raise Http404('No such proof file.')

    # Determine content type from the STORED path, not the untrusted filename.
    # Only inline types in the allowlist; everything else forces download.
    _root, ext = os.path.splitext(absolute)
    content_type = INLINE_CONTENT_TYPES.get(ext.lower())
    if content_type:
        disposition = 'inline'
    else:
        content_type = 'application/octet-stream'
        disposition = 'attachment'

    # Sanitize the filename so it cannot corrupt the header or exploit the browser.
    try:
        filename = get_valid_filename(entry.get('name') or 'proof')
    except SuspiciousFileOperation:
        filename = 'proof'
    response = FileResponse(open(absolute, 'rb'), content_type=content_type)
    response['Content-Disposition'] = '%s; filename="%s"' % (disposition, filename)
    response['X-Content-Type-Options'] = 'nosniff'
    return response
