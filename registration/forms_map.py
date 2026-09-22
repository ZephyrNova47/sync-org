"""Question ID to Registration field, one map per Google Form.

These IDs are not secret, so they live in version control where a change to
them is reviewable. The form IDs that select which environment's forms to read
come from the environment instead — see orgreg/settings.py.

To fill these in: open the form, then
    GET https://forms.googleapis.com/v1/forms/<formId>
and read `items[].questionItem.question.questionId` alongside each title.
A question ID that is not listed here is logged as a warning on every sync and
its answer is kept in Registration.raw_response.
"""

# Form "Register" — 1rSsiuIIDN0bBH6gfYXFU85XJ6ZDokg3ORecA39Evjos
# Read from the Forms API on 2026-09-22. Editing a question in the form can
# change its ID; an unmapped ID is warned about on every sync and its answer is
# kept in Registration.raw_response, so drift is repairable by backfill.
NEW_ORG_MAP = {
    '6e1bb7d5': 'email',
    '22b2ddec': 'applicant_name',
    '741b8004': 'vnoj_username',
    '2123bb4f': 'workplace',
    '41b3d04d': 'organization_type',
    '065d57d2': 'proof_files',
    '217c9dd9': 'about',
    '72243612': 'codeforces',
    '3b11ffaf': 'facebook',
    '537aeb9e': 'reason',
    '074893dc': 'commitment',
    # '3d711956' is the "message the VNOI page" confirmation tick. It carries no
    # information, so it is deliberately unmapped and lives in raw_response.
}

# Form: "Xác minh tổ chức" / Verify an existing organization — does not exist yet.
KYC_MAP = {
}
