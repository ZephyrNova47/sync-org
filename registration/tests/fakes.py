"""A stand-in for GoogleClient. No test in this project touches the network."""


class FakeGoogleDownloadError(Exception):
    pass


class FakeHttpError(Exception):
    """Shaped like a googleapiclient.errors.HttpError: it carries resp.status."""

    class _Resp:
        def __init__(self, status):
            self.status = status

    def __init__(self, status):
        super().__init__('HTTP %s' % status)
        self.resp = self._Resp(status)


class FakeGoogleClient:
    def __init__(self, responses, files, fail_files=frozenset(), forms=None):
        self.responses = responses          # form_id -> list of response dicts
        self.files = files                  # file_id -> bytes
        self.fail_files = set(fail_files)   # file_ids that raise on download
        self.forms = forms or {}            # form_id -> form definition dict
        self.downloaded = []                # every file_id requested, in order
        self.listed = []                    # every (form_id, since) pair
        self.got_forms = []                 # every form_id requested via get_form

    def list_responses(self, form_id, since):
        self.listed.append((form_id, since))
        for response in self.responses.get(form_id, []):
            yield response

    def get_form(self, form_id):
        self.got_forms.append(form_id)
        return self.forms[form_id]

    def download_file(self, file_id):
        self.downloaded.append(file_id)
        if file_id in self.fail_files:
            raise FakeGoogleDownloadError('cannot download %s' % file_id)
        return self.files[file_id]
