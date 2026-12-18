# Proposal

## Why

Resolved identities are now substantial (430 identities, 666 memberships) but not yet useful for acquisition: nothing compares an identity's enumerated works against verified byte coverage, harvest selection processes unverified occurrences in bare post-id order (downloading mirrors of already-verified works while uncovered works wait), and the shipped `distinct_new_works` metric counts newly verified MD5 values — the operator corrected this: distinct new works are work components, and both numbers must be reported separately.

## What Changes

- New offline identity portfolio report: for one or more confirmed identities, enumerate the works of every member (attribution entities through retained tag links, accounts through post participation), group them into work components, classify coverage (file-verified / metadata-only / listed-without-occurrence), and name acquisition candidates with stable occurrence selection references. No network access, no writes.
- `download-fresh` selection becomes deliberate harvesting: uncovered work components first, new representations of covered works second, deterministic within tiers; optional identity scoping (`--identity`, repeatable) restricts the harvest to confirmed identities' members' posts; occurrences whose declared MD5 is already file-verified are skipped by default with an explicit count (opt-in `--include-known-md5`), because downloading known-identical bytes adds no work.
- `download-fresh` reporting corrected: the summary reports `new_verified_md5s` (distinct MD5 values newly file-verified) AND `new_work_components` (distinct work components that gained their first file-verified occurrence through this operation) — replacing the mislabeled `distinct_new_works`.
- The X account timeline audit and the abstention-population analysis run alongside (analysis artifacts, not spec'd behavior); any X timeline channel lands as its own change if feasible.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `artist-library-expansion` — adds the identity portfolio holdings report requirement (members' works vs verified coverage, offline, acquisition candidates).
- `remote-media-acquisition` — modifies the interleaved operation's summary semantics (both metrics) and adds the harvest-selection requirement (uncovered-first ordering, identity scope, known-identical skip).
