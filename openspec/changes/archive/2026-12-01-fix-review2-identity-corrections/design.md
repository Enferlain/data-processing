## Decisions

### D1: The generator retains what the confirm path retains

`upsert`'s conflict clause clears `target_reference_id` whenever the new row carries a resolved
target — the account-candidate hygiene. For attribution candidates, nw9 deliberately retains
the reference as claim provenance (the handle-resolution report reads it); the generator
clearing it on re-discovery contradicts that design and breaks `release_handle_reference`'s
predicate (reference-scoped), stranding the account target. The conflict clause becomes
kind-conditional: attribution candidates keep `excluded.target_reference_id` (the key includes
the reference tuple, so a conflict is the same reference). Release then un-targets exactly
what the binding retargeted, and a later re-discovery of the unresolved reference cannot
resurrect anything (`COALESCE` keeps the released NULL).

### D2: Temporal = window containment

`temporal` requires `first_observed_at <= claim_observed_at <= claimed_handle_last_observed_at`
— the account held the claimed handle when the claim was observed. `historical` covers both
sides of the window: claim before first (handle acquired after the claim — reuse risk) and
claim after last (the account renamed away before the claim — the directory listing lags).
The binding operation is unchanged: its fail-closed guard is history presence with evidence
recorded; the report now describes that evidence accurately.

### D3: The provenance fallback follows a real path

For an account member without account-candidate provenance, the fallback selects the latest
confirmed attribution candidate whose `target_account_id` is that account AND whose subject
entity is a member of the same identity — the candidate that actually created the membership.
If no such candidate exists the member reports `membership_without_provenance` (the existing
defensive exclusion) rather than citing an unrelated decision.

### D4: The post-tag chain composes existing pieces

Post branch addition: for each artist-category tag of the post, linked attribution entities
via `attribution_tag_links` (any basis — vnq's bridge). Each linked entity surfaces as an
EXPLICIT observed-attribution target (source `post_tag:<tag_id>`), and when it holds confirmed
identity membership, that identity's members enumerate under CONFIRMED authority with the
D3-corrected provenance — the same composition as the participant path (9gm). Deduplication
is unchanged (`_deduplicate` prefers CONFIRMED over EXPLICIT for the same target).

### D5: Migration 0047 restores the guard

`CREATE TRIGGER IF NOT EXISTS attribution_match_candidates_no_delete` mirroring 0029's
definition — a new migration because 0046 already applied to the live catalog; replay-safe
under repair-flow rewinds.
