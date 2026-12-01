## Why

Operator review round 2 (2026-12-01) verified five defects in the shipped identity work, two of
them live regressions: `CandidateGenerator.upsert` clears the retained reference so a released
binding can leave a stale confirmable account target; migration 0046 dropped
`attribution_match_candidates_no_delete` with the table rebuild (verified missing on the live
catalog). Three accuracy corrections: temporal corroboration misdescribes ownership when the
account renamed away before the claim; the sibling-provenance fallback cites an attribution
decision that may not connect the account at all; post-seeded expansion never consumes the
post_tags → attribution_tag_links → entity → confirmed-identity chain.

## What Changes

- **Generator retention (finding 1)**: `upsert` retains `target_reference_id` on attribution
  candidates (the claim provenance nw9's confirm path already retains); account candidates
  unchanged. A released binding can no longer strand a confirmable target.
- **Temporal window (finding 2)**: corroboration is `temporal` only when the claimed handle's
  observation window on the account contains the claim time; `historical` covers both
  acquired-after-claim and abandoned-before-claim.
- **Connecting provenance (finding 3)**: the account-member fallback selects a confirmed
  attribution candidate whose target is this account and whose subject entity is a member of
  the same identity — the actual supporting path, never an unrelated identity decision.
- **Post-tag chain (finding 4)**: post-seeded expansion consumes post artist tags through their
  tag links: linked entities surface as observed attributions and their confirmed identities'
  members as CONFIRMED targets.
- **Storage guard (finding 5)**: migration 0047 restores the no-delete trigger (0046 is
  already applied live; `CREATE TRIGGER IF NOT EXISTS` is replay-safe).

## Capabilities

### cross-platform-match-review
- Modified: Attribution candidates target attribution entities directly (claim provenance
  retained on re-discovery)
### link-resolution
- Modified: Handle references report temporal account evidence (window semantics)
### artist-library-expansion
- Modified: Target selection retains its authority and provenance (connecting provenance,
  post-tag chain)
