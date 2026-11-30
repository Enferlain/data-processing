## Why

Operator review finding 5: the provider-declared upgrade in `_write_attribution_tag_link`
retroactively relabels existing name-inferred rows (`UPDATE ... SET link_basis='provider_declared'`
for every row of the entity-tag pair) while leaving their original raw-observation provenance
intact — an evidence mislabel: a row bound to a name-only observation now claims the provider
declared it.

## What Changes

- **Observations are retained**: each fetch writes its own link row keyed by its raw
  observation; cross-observation relabeling never happens. A provider-declared re-extraction of
  the SAME raw observation may upgrade that row only (provenance stays true for the same bytes).
- **Consumers project the strongest currently supported basis**: the disagreements projection's
  tag-implied channel reports one entry per (entity, tag) with the strongest basis across the
  retained rows (`provider_declared` over `name_inferred`), deduplicated per pair.

## Capabilities

### remote-metadata-sync
- Modified: Attribution persistence links provider-declared tags (retention semantics)
