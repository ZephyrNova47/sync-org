# Build status — updated 2026-09-22

Plan: `docs/superpowers/plans/2026-09-21-org-registration-service.md`
Spec: `docs/superpowers/specs/2026-09-21-org-registration-service-design.md`
Branch: `feat/initial-service` (off `main` @ e459fa5)

Paused because five consecutive subagent dispatches failed — one account
rate limit, then four 600s watchdog stalls — during what appeared to be a
platform-side outage. Controller tooling stayed healthy and the repository
was verified intact after each failure. No work was lost.

This file duplicates the essentials of the run ledger at
`.superpowers/sdd/2026-09-21-org-registration-service/progress.md`, which is
git-ignored scratch and would not survive `git clean -fdx`.

## Where the build is

| Tasks | State |
|---|---|
| 1–8 | Complete, committed, independently reviewed clean |
| 9 | Code complete and committed (`1296689`). **Its fix round has no independent re-review** — see the gap below |
| 14 | Complete, committed (`7b8371b`), reviewed clean. Runs before Task 10 |
| 10–13 | Not started: review queue, approve/reject, sync-cursor admin, docs |

80 tests pass; `manage.py check` is clean; no migrations outstanding.

## Live Google access — verified working 2026-09-22

Service account `orgreg-sync@gen-lang-client-0471927749.iam.gserviceaccount.com`,
shared as Editor on the "Register" form. Forms and Drive APIs enabled in project
`97569645304`. `GOOGLE_FORM_NEW_ID` reads successfully (0 responses so far). All
eleven question IDs are mapped in `registration/forms_map.py`, verified against
the live form. `GOOGLE_FORM_KYC_ID` is still empty — that form does not exist
yet, so every row will be `kind=new` until it does.

Setup instructions: `docs/google-setup.md`.

## To resume

1. Re-review the Task 9 fix: `review-02271d6..1296689.diff` against
   `task-9-brief.md`. The controller's own adversarial read is in the ledger
   and found no remaining hole, but it is not an independent seat.
2. Then Tasks 10–13 normally: brief → implementer → task review → fix loop.
3. Then the final whole-branch review on the most capable model, pointed at
   the deferred-minor list in the ledger.

## Decisions taken on the user's behalf

Each of these is a judgement call made without asking. Undo any you disagree with.

**Pre-flight**
- Rewrote a vacuous Task 1 test whose `or` short-circuited so it passed regardless.
- Kept the duplicated `organization_label` (model property + admin display method).
- Required imports at the top of files the plan said to "append" to.
- Kept `select_for_update()` though SQLite ignores it; real protection is `flock` + unique `response_id`.
- Corrected Task 12's file list (it named a file none of its steps touch).

**During the run**
- Deleted the dead `env()` helper the Task 1 review flagged.
- Added `blank=True` to `proof_files`, against the plan's own code — a registration with no uploads is legitimate.
- Renumbered Task 4's migration to `0003` after the Task 2 fix consumed `0002`.
- Hardened `map_response` against malformed uploads, but **rejected** making
  `responseId`/`createTime` optional: the sync engine needs them to raise, and
  optional IDs would break the unique-`response_id` deduplication.
- Reverted "only emit non-empty fields", which would have stopped a respondent's
  cleared field from ever clearing.
- **Watermark:** chose to hold it entirely on any failure rather than clamp to the
  earliest failure. A permanently-bad response now stalls that form's watermark
  (visible via `last_error` and a non-zero exit) instead of silently skipping a
  submission. Clamping was rejected because responses failing inside `map_response`
  have no usable timestamp.
- Made proof files reconcile by `file_id`, so a replaced identity document is
  re-fetched rather than leaving the reviewer looking at the superseded one.
- Moved argument validation before `build_client()` and gave `--since` a real error.
- **Restored the `.jpg/.jpeg/.png/.webp/.pdf` allowlist** at the proof view, closing a
  stored-XSS hole against reviewers. This reverses my own earlier deferral of the
  same issue in Task 7, where I wrongly reasoned it was unexploitable.
- Accepted that a PDF served inline can run sandboxed JavaScript in the browser's
  PDF viewer. Deliberate: it cannot reach this origin, and PDF is essential here.
- Committed Task 9's fix myself after three agents died mid-round. I wrote none of
  that code — only `git add && git commit`, after verifying the suite.

## Deferred minor findings

Recorded in the ledger for the final whole-branch review. The one most worth a
decision: `retry_proof_files` has no `is_pending` guard, so it can re-fetch a Drive
file for an already-approved registration and substitute evidence behind a completed
decision. Also outstanding: no extension allowlist at ingestion in `_store_bytes`
(defence in depth; the exploit path is already closed at the view), no size cap on
downloads, Drive downloads inside the open transaction, and `sync_all` treating an
empty `form_ids` list as "everything".
