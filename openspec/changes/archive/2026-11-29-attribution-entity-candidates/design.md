## Decisions

### D1: The CHECK rebuild follows the 0029/0044 house pattern

Migration 0046 rebuilds `attribution_match_candidates` (additive column, replay-safe):
`target_account_id OR target_reference_id OR target_attribution_id` (at least one), and the
reference-kind triggers extended: an account reference target stays account-object-kind; an
`artist` reference target must be artist-object-kind. `candidate_key` semantics unchanged —
new entity-targeted candidates get fresh keys (identity = kind, subject, relation, reference
tuple), never colliding with account-targeted rows.

### D2: Generation resolves artist references to entities at candidate time

The generator's new branch: `subject_kind == 'attribution'` and
`reference['object_kind'] == 'artist'` and `identifier_kind == 'stable_id'` — resolve
`attribution_entities` by `(platform_id, instance_host, provider_attribution_id =
native_identifier)`. Resolved and not the subject itself →
`upsert(target_kind='attribution')` with `resolved_id`; unresolved reference targets ride the
same reference-retained path account candidates use (a later promotion/fetch resolves them —
the upsert's `COALESCE` retarget then fills `target_attribution_id`). Evidence shape matches
the account branch (`official_link`, strong, subject-to_target).

### D3: Confirmation reuses the identity machinery with entity-entity edges

`confirm_attribution_identity` extends to entity targets: no account creation (both sides are
retained entities), find-or-extend the identity across BOTH entities' memberships (conflict if
both exist and differ), insert both entity memberships with candidate/decision provenance.
Conflict detection adds the entity-pair rejected-prior check (same pair shape, account or
entity target). `rebuild_identity_component` closes over entity-entity edges (same union-find
node space, new edge list from confirmed entity-targeted candidates). Account-target and
entity-target candidates coexist on one entity.
