# records

The catalog's vocabulary and row contracts: the frozen `*Record` dataclasses and the
`validate_*` predicates that every writer and projection uses.

## What belongs here / what does not

- Belongs: closed vocabularies (statuses, states, kinds, patterns), frozen dataclasses
  for persisted row shapes, validators that fail closed on unknown values.
- Does not: SQL (`persistence/`), HTTP/provider shapes (`adapters/contracts.py` — except
  the transport-pair validator, which is re-exported from `adapters.contracts` because
  transport identity is provider vocabulary), business policy.

## Module organization

- `common.py` — shared vocabularies (tag categories, event types, evidence stances,
  remote outcomes, budget boundaries, secret-free identity rules).
- `catalog.py`, `discovery.py`, `relationships.py`, `remote.py`, `storage.py`,
  `library.py`, `acquisition.py`, `lookup.py`, `metadata.py` — per-domain record families
  and validators.

The package `__init__` re-exports the full public vocabulary (~175 names, 51 record
families). This surface is a declared stability contract, pinned by
`tests/test_persistence_compatibility.py` (name count, dataclass field digests, frozen
behavior) — extend it, never shrink it silently.

## Public entry points

`from media_catalog.records import AccountRecord, validate_review_state, …` — the
package path is the canonical import surface for every consumer.

## Dependencies

`adapters.contracts` (one symbol: `validate_transport_pair`). Nothing else.

## Known limitations

- The vocabulary is media-shaped (the repo's only data family); kernel generalization
  happens by addition, not rename (see the provenance-kernel plan).
- `TAG_CATEGORIES` here is the canonical set including `unknown`; provider-specific
  ordered variants live with their adapters.
