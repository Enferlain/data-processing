## Context

- nw9 (change confirm-attribution-candidates) added `identity_attribution_entities`
  (provenance-bearing, one identity per entity) and the generalized mixed-component identity
  rebuild; account and attribution memberships now share one identity space.
- `library/planning.py:_candidate_choices` account-seed branch enumerates confirmed account
  siblings via an `identity_accounts` self-join gated on confirmed candidate + decision
  (lines 540–571); attribution members are invisible.
- `projections/attribution.py:_confirmed_join` joins participant accounts only, by
  `native_account_id` with **no platform predicate** — a latent cross-platform false-join
  (numeric ids collide across platforms), and tag-implied attribution entities
  (identity_kind `attribution_entity`, live since the vnq writer) never participate.

## Goals / Non-Goals

**Goals:** both consumers see entity members; account-account joins become platform-qualified;
existing account-sibling and account-join behavior otherwise unchanged.

**Non-Goals:** new membership machinery (nw9); post-seed identity sibling enumeration (the post
branch never enumerated confirmed siblings of any type — unchanged); identity queries, conflict
detection, reversal (nw9); auto-selection of ambiguous targets (an identity holding several
targets still requires an explicit selection).

## Decisions

### D1: The sibling loop is mirrored, not abstracted

The attribution-sibling query in `_candidate_choices` mirrors the account-sibling loop exactly
(same `identity_accounts seed_membership` entry, same confirmed candidate + decision gating,
same CONFIRMED authority and `attribution_candidate:{id}/decision:{id}` reference), resolving
through the existing `_attribution_target` (capability gating and its exclusion rows come
free). Two parallel loops read clearer than a parameterized union here; the account loop is
pinned by existing tests.

### D2: The confirmed-join enumerates member-type pairs, platform-qualified

`_confirmed_join` collects each end's attribution as platform-qualified member keys —
participant entries as account members, tag-implied entries as entity members — and checks
same-identity pairs for every non-empty combination: account×account, entity×entity, and both
mixed directions. Identity-equality guards (`account_id <>`, `attribution_entity_id <>`) keep
trivial same-member pairs from counting as joins. The account×account query gains platform
predicates (fixing the cross-platform native-id false join — the member keys were already
platform-qualified upstream); the existing test seeds same-platform accounts and is unaffected.
Mixed joins have no equality guard needed: an account and an entity are different members by
construction.

## Risks

- Selection semantics: an account seed whose identity holds both an account sibling and an
  entity sibling now yields two choices (explicit selection required) — same behavior as two
  account siblings today; the ambiguous-seed requirement already covers it.
