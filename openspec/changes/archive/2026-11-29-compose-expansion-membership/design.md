## Decisions

### D1: Entity seeds mirror the account seed path

`plan_library_expansion` accepts `attribution:ID` seeds. `_seed_revision` gains an attribution
branch — a lightweight stable digest over the entity row, latest snapshot, and latest primary
name (mirroring `_account_seed_revision`'s shape; no capability check at revision time). The
`_candidate_choices` attribution branch: the seed itself resolves through `_attribution_target`
EXPLICIT (capability failures become bounded exclusions, like the account seed), then the
confirmed identity's siblings enumerate — accounts via the D2-fixed membership query and
entities via the existing entity-sibling shape, both seeded from
`identity_attribution_entities seed_membership`.

### D2: Sibling provenance falls back to the confirming attribution decision

The account-sibling query enumerates ALL account members of the seed's identity with LEFT
JOINs to the account candidate/decision (confirmed-gated when present) and a fallback to the
identity's attribution-membership provenance (the confirming attribution candidate + decision
that created the membership). A member carries account provenance, attribution provenance, or
was never confirm-backed (excluded defensively); the CONFIRMED reference cites whichever
candidate and decision actually made the membership — never a fabricated account-candidate
reference. The same fallback applies to entity siblings seeded from entity identities.

### D3: Numeric e621 records resolve through the retained tag link

`_e621_attribution_target` keeps `tag:<ID>` as the direct form (unchanged); a plain-numeric
provider id now resolves the entity's retained tag link instead of failing outright: exactly
one distinct artist-category tag across `attribution_tag_links` (strongest currently supported
— the link basis is per-observation and projected strong-side by consumers) makes the entity
eligible with that tag's id; zero links or several distinct tags stays fail-closed with the
reason ("no retained artist tag link" / "ambiguous artist tag links"). The revision digest
covers the link set so a relink invalidates plans. Alias ids (`alias:<ID>`) stay closed (not a
tag identity).

### D4: Post seeds consume participant membership

The post branch, after participants and observed attributions, enumerates each participant
account's confirmed identity's attribution-entity members (CONFIRMED authority, capability
gated through `_attribution_target`) — the artist resolved through identity membership joins the
expansion candidates, not only through post_external_references.

## Risks

- Sibling enumeration over all members can grow with identity size; bounded by
  MAX_EXCLUSIONS and the choice cap conventions of the existing loops (same shape as today).
- Numeric-record tag links are per-observation evidence; Unit 4 (f7c) moves basis projection
  to consumers — the tag identity used here (which tag) is stable across that change.
