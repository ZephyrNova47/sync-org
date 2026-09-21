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

# Form: "Đăng ký tổ chức mới" / Register a new organization
NEW_ORG_MAP = {
    # '<questionId>': '<Registration field>',
    # 'REPLACE_ME_applicant_name': 'applicant_name',
    # 'REPLACE_ME_email': 'email',
    # 'REPLACE_ME_facebook': 'facebook',
    # 'REPLACE_ME_phone': 'phone',
    # 'REPLACE_ME_name': 'name',
    # 'REPLACE_ME_slug': 'slug',
    # 'REPLACE_ME_short_name': 'short_name',
    # 'REPLACE_ME_about': 'about',
    # 'REPLACE_ME_reason': 'reason',
    # 'REPLACE_ME_proof': 'proof_files',
}

# Form: "Xác minh tổ chức" / Verify an existing organization
KYC_MAP = {
    # 'REPLACE_ME_applicant_name': 'applicant_name',
    # 'REPLACE_ME_email': 'email',
    # 'REPLACE_ME_facebook': 'facebook',
    # 'REPLACE_ME_phone': 'phone',
    # 'REPLACE_ME_organization_name': 'organization_name',
    # 'REPLACE_ME_proof': 'proof_files',
}
