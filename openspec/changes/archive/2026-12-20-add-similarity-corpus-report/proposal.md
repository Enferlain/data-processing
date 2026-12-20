# Proposal

## Why

The verified corpus has outgrown ad-hoc measurement: 899 file-verified work
components across 830+ byte-verified assets, with cross-platform mirrors,
sample/original versions, multi-page works, and per-identity component pools
accruing from every acquisition batch. The deferred similarity experiments
(crop-resistant matching, near-duplicate tolerance, identity ranking) need
these experiment material categories identified by stable asset ids and
re-derivable offline — today the only derivation is a throwaway script.

## What Changes

- Add an offline, read-only corpus report that derives the similarity-experiment
  material categories from retained facts (work components, verified assets,
  identity attribution): byte-identical cross-platform copies, cross-platform
  same-work components (near-duplicate re-encodes), multi-asset version
  components, multi-page works, and per-identity hard-negative pools.
- Expose it as a catalog CLI command so the corpus state is one bounded
  invocation away after every acquisition batch, with stable asset ids in the
  output and counts for anything beyond listing caps.
- No model downloads, no GPU inference, no new catalog state, no provider
  requests — the report is pure read-time derivation, the same contract as the
  portfolio report.

## Capabilities

### New Capabilities

- `similarity-corpus-report`: offline derivation and reporting of the
  similarity-experiment material categories from the verified corpus.

### Modified Capabilities

None — the report derives from existing retained facts (work components,
occurrence-asset links, identity attribution) and adds no requirement changes
to existing capabilities.

## Impact

- New module `src/media_catalog/corpus/` (derivation) and a new CLI family
  (`catalog corpus`) wired in `cli_commands/`.
- Tests over seeded catalogs covering each category shape.
- Documentation: the plan doc records the first measured corpus state.
