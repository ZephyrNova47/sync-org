"""Proof uploads are identity documents.

They are stored outside anything the web server serves, and this view is the
only way to read one. A UUID filename is obscurity, not access control, which
is why the check here is a staff session rather than an unguessable URL.
"""

import mimetypes
import os

from django.contrib.admin.views.decorators import staff_member_required
from django.conf import settings
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404

from registration.models import Registration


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
    if not absolute.startswith(root + os.sep) or not os.path.exists(absolute):
        raise Http404('No such proof file.')

    content_type, _encoding = mimetypes.guess_type(entry.get('name', absolute))
    response = FileResponse(open(absolute, 'rb'),
                            content_type=content_type or 'application/octet-stream')
    response['Content-Disposition'] = 'inline; filename="%s"' % entry.get('name', 'proof')
    return response
