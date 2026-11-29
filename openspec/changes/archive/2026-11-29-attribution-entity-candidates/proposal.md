## Why

Operator review finding 3: attribution entities cannot be direct candidate targets —
`attribution_match_candidates` supports only account targets (CHECK + trigger enforced), and the
candidate generator only emits attribution-subject + account-reference candidates. Two
attribution entities claiming the same identity (e621 d-rex + danbooru d-rex) have no direct
review path; `vqv` (lexical matching) and `jmo` (alias evidence) both produce exactly these
pairs and depend on them.

## What Changes

- **Schema**: `attribution_match_candidates` gains `target_attribution_id` (FK to
  `attribution_entities`), with the CHECK and target-kind triggers rebuilt to accept an
  attribution target (migration 0046, house rebuild pattern — replay-safe).
- **Generation**: the candidate generator emits an attribution-attribution candidate when an
  attribution-subject link occurrence recognizes an `artist`-kind stable-id reference that
  resolves to another platform's attribution entity (an artist directory listing another
  provider's artist record). Self-targets never candidate.
- **Review**: confirmation joins the two entities into one identity directly (no intermediary
  account); conflicts cover rejected priors on the entity pair and cross-identity membership;
  reversal recomputes the mixed component with entity-entity edges.

## Capabilities

### cross-platform-match-review
- Added: Attribution candidates target attribution entities directly
