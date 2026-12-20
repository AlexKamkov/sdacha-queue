---
name: rule-change
description: How to change booking eligibility, window availability, or a booking/cancellation rule in Sdacha Queue — from owner-approved behaviour to contract, design and tests.
triggers:
  - the task changes a booking, cancellation or attendance rule
  - the task changes whether a window or slot is available for booking
  - a threshold, refusal code or check order changes in backend/app/rules.py
  - a change to api/openapi.yaml that follows from a reglament clause
checks:
  - python3 tools/check_refs.py
  - npx -y @fission-ai/openspec@2.2.0 validate --all --strict
  - npx -y @redocly/cli@2.85.0 lint api/openapi.yaml
  - cd backend && uv run pytest -q
  - docker run --rm -v "$PWD:/w" -w /w tufin/oasdiff breaking base-openapi.yaml api/openapi.yaml --fail-on ERR
---

# Skill: change a booking rule

## Decision gate

Before drafting a normative requirement or contract shape:

- Read both the active reglament and applicable `D-NN` decisions. The MCP resources
  `reglament://<active edition>` and `owner-decisions://product` expose these sources.
- If the task introduces a behaviour not covered by either source, stop at the proposal and ask the
  product owner. Record the approved answer in `docs/product/owner-decisions.md`; if it changes a
  booking rule, obtain an approved reglament amendment too. Do not mark the issue ready or invent a
  default.
- For a window-level availability change, confirm that only a teacher can close it and ask who may
  reopen it and which booking actors are blocked. Resolve what happens to existing bookings and
  attendance, how the required reason is validated, stored, edited and retained, and any visibility
  beyond the required student display. Resolve how the new block interacts with taken/cancelled,
  time-based and user-specific blocks. Include the simultaneous close-versus-book case if applicable.

## Input

- A clause of the reglament edition in force (`docs/reglament/REG-QUEUE-2.md`, §N.M) or an owner
  decision D-NN from `docs/product/owner-decisions.md`.
- The change spec in `openspec/changes/<id>/`: proposal, spec delta, tasks.
- If the clause is not in the reglament — stop and ask the owner. Interpreting the rule yourself is
  not allowed.

## Change

- `backend/app/rules.py` — pure rule functions, no database and no clock;
- `backend/tests/test_boundaries.py` — threshold boundaries;
- `api/openapi.yaml` — response shape, refusal code, contract version;
- `frontend/src/view.ts` — a state row per `design/state-map.md`.

## Do not change

- `backend/app/generated/models.py` and `frontend/src/api/schema.d.ts` — generated from the
  contract: `sh backend/scripts/gen.sh` and `npm run gen` in `frontend/`.
- `docs/reglament/**` — the owner changes the reglament.
- Expectations of already written tests.

## Steps

1. Take the reglament edition in force by metadata (`status: active`, `effective_from`), not by the
   highest number: `REG-QUEUE-3` is a draft.
2. Confirm the decision gate above is closed. Write a given → when → then scenario for every
   accepted behaviour and edge case into the OpenSpec change; cite the reglament clause or the D-NN.
3. A new refusal code appeared — add it to the contract's `ErrorCode` with the clause it rests on.
   Order of edits: spec → contract → code.
4. Fix the rule in `backend/app/rules.py`. One function decides, and both the POST and the
   availability flags call it (see `booking_block`), so the flag in GET and the POST response never
   disagree at the same moment.
5. Put the threshold boundary in `backend/tests/test_boundaries.py`: three cases — a second before
   the threshold, exactly at it, a second after. Example: `LEAD_CASES = [(7201, 201), (7200, 201),
   (7199, 409)]`.
6. If the visible state changes, update `design/state-map.md` first, then `frontend/src/view.ts` and
   its tests. Map each block reason separately; do not collapse distinct reasons into one generic
   unavailable variant when the UX must explain why booking is blocked.

## Never

- Edit a test expectation to get a green run.
- Change the reglament to fit the code.
- Interpret a disputable rule yourself: stop and ask the owner.
- Hand-edit generated files.
- Say «done» until every command in `checks` has passed.
