## Decisions

### D1: Platform scoping and corroboration levels in the report

`_CANDIDATE_SQL` gains the reference's platform predicate (handles are platform-namespaced
strings; `x.com/d_rex` and a same-named account on any other platform are unrelated).
Corroboration per (reference, candidate account) row:

- `temporal` — the claim's earliest link-observation time exists and the account's first
  observation under the claimed handle precedes it: the account already held the handle when
  the directory claim was recorded.
- `historical` — the account's first observation under the handle postdates the claim (the
  account acquired the handle after the claim was observed: handle-reuse risk) or the claim
  time is unknown.
- `unilateral` — no candidate account on the platform (unchanged).

`ambiguous` marks references with more than one candidate account (X recycles handles; a
multi-account history weakens any single join). `renamed` is unchanged (claimed handle differs
from the account's latest). New row fields: `claim_observed_at`,
`claimed_handle_last_observed_at`, `ambiguous`.

### D2: Binding is a review action with an append-only ledger

New table `handle_binding_decisions` (reference, account, decision `bound`/`released`,
evidence first/last observed handle times, claim observed time, note, decided_at; immutable
triggers mirroring the candidate-decision tables). `MatchReviewService.bind_handle_reference`
/ `release_handle_reference`:

- Bind guards, fail-closed: reference exists, is account/handle-kind, is not already bound;
  account exists and is on the reference's platform; the account's snapshot history shows the
  claimed handle (case-insensitive) — the temporal evidence backing the decision. The decision
  row records the evidence times.
- Bind effects: `platform_references.resolved_account_id` set; pending attribution candidates
  targeting the reference gain `target_account_id` (reference retained) — the normal nw9
  confirmation then works; confirmed candidates are untouched.
- Release: un-resolve the reference, un-retarget the pending candidates this binding retargeted
  (`target_account_id` NULL where they still point at this reference and account), record the
  `released` decision. Confirmed candidates keep their decisions and membership — their
  reversal goes through review.

Stable-id references never enter this path (they resolve at write time); one live binding per
reference (re-binding a different account requires release first).

### D3: CLI surface

`catalog handle-bind <catalog> <reference_id> --account ID [--note]` and
`catalog handle-bind <catalog> <reference_id> --release [--note]` in the review family
(ingest.py), JSON output, mirroring `match-review`'s shape.
