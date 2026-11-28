## Why

Confirming an attribution candidate today flips its state and stops (audit a24, wire W2, live: d-rex's
two pending candidates). No reference resolution, no identity membership, no participation: the
confirmed relationship is invisible to every identity consumer. The account-candidate machinery
already does all of this for account subjects — attribution candidates need the same semantics with
attribution entities as first-class identity members.

## What Changes

- **Confirmation resolves stable-id references**: confirming a same-identity attribution candidate
  whose target reference exposes a stable native account id creates the metadata-empty account
  (platform + native id, like account candidates), resolves the reference, records the account
  target on the candidate (keeping the reference for claim provenance), and joins the identity —
  the subject attribution entity and the target account become members of one identity, with the
  candidate and decision recorded as membership provenance.
- **Handle references defer**: confirming a handle-reference candidate fails closed with an
  actionable diagnostic naming the temporal handle-resolution path (the onu report); the candidate
  stays pending and nothing is recorded.
- **Attribution entities become identity members** (new `identity_attribution_entities` table,
  provenance-bearing, one identity per entity): two attribution entities confirmed to the same
  account join one identity directly — the account is a member, not a bridge, and no social
  account needs to pre-exist.
- **Conflicts are detected, recorded append-only, and fail closed**: confirming against a
  previously rejected same-identity claim on the same pair, or across two existing different
  identities, records a conflict row (`attribution_identity_conflicts`, append-only) and rejects
  the confirmation with the conflict named.
- **Reversal recomputes membership**: un-confirming removes the entity's (and any only-thereby
  membered account's) membership while retaining the full decision ledger; the account-candidate
  identity rebuild generalizes to mixed account/entity components so entity memberships can never
  be orphaned by account-side merges.
- **Query surfaces**: confirmed attribution candidates report their identity in the review response
  and in `match-show` (identity members: accounts and attribution entities); the handle-resolution
  report continues to show confirmed claims (candidate keeps its reference).
- **Library expansion eligibility**: a confirmed entity remains an eligible explicit expansion
  target (existing machinery; composition verified).

Identity-consumer extensions beyond membership (library confirmed-sibling enumeration, the
disagreements projection's confirmed-join exclusion) are bead `data-processing-3ig`.

## Capabilities

### cross-platform-match-review
- Added: Attribution confirmation resolves references and joins identities
