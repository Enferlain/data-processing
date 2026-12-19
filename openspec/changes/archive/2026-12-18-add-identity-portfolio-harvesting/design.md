# Design

## Context

Resolved identities (430 identities, 666 memberships) end at confirmation today:
nothing tells the operator which works of a confirmed artist are verified
byte-wise, which exist only as metadata, or which occurrence to download to
cover the next gap. The content pilot's harvest selection was bare post-id
order over unverified occurrences, and its `distinct_new_works` metric was
corrected by the operator: it counted newly verified MD5 values, not work
components.

## Decisions

- **Portfolio report module**: `src/media_catalog/library/portfolio.py`,
  exposed as `catalog library portfolio <catalog> --identity N [--identity M]
  [--json]`. The library family already owns identity-anchored expansion;
  the holdings report is its read-only complement. It composes three retained
  facts: membership rows (`identity_attribution_entities`,
  `identity_accounts`), work components (`WorkComponentIndex` — the same
  machinery R9 counts through), and verified coverage (`occurrence_assets` →
  `assets.verified_md5`). Attribution sides resolve their posts through
  retained tag links (the `_entity_post_ids` shape the resolution policy
  already uses); account sides through `post_participants`.
- **Coverage classification per component**: `file_verified` (some member post
  has an occurrence linked to an asset with a verified md5), `metadata_only`
  (member posts have unverified occurrences), `listed_without_occurrence`
  (member posts carry no media occurrence). Acquisition candidates are the
  uncovered components' occurrences with remote URLs, named as
  `OCCURRENCE[:VARIANT]` selection references the acquisition planner already
  parses.
- **Harvest selection in `interleaved.py`**: selection runs offline before
  the loop. Two tiers: uncovered-component posts first, then covered-component
  posts; deterministic `(tier, post_id)` order. Identity scope resolves member
  posts through the same membership joins as the report; an unscoped run keeps
  the whole platform population. Known-identical skip: an occurrence whose
  declared MD5 is already among the catalog's file-verified md5s is excluded
  from the per-post unverified-occurrence pick (reported), overridable with
  `--include-known-md5`.
- **Reporting fix**: the summary carries `new_verified_md5s` (distinct md5
  values newly verified by this run) and `new_work_components` (distinct
  components that gained their first file-verified occurrence through this
  run, counted via `WorkComponentIndex` before/after). `distinct_new_works`
  is removed — mislabeled by design. The component count needs the index built
  twice per batch (before and after); acceptable at batch scale (the index is
  already built once per resolution run over the same catalog).
- **CLI**: `catalog assets download-fresh` gains `--identity` (repeatable) and
  `--include-known-md5`; `catalog library portfolio` is a new subcommand. Both
  stay offline at planning time.

## Risks / Trade-offs

- `WorkComponentIndex` builds over the whole posts table; the before/after
  builds make a batch O(2 × index build). Bounded batches (item/byte/time
  caps) keep this acceptable; if it grows, snapshot only the touched posts'
  components.
- Identity-scope membership joins can produce large member post sets for
  productive artists; the item cap bounds execution, and the report is
  read-only.

## Open Questions

None — the X timeline channel audit (butterchalk's zero-post account gap) is
deliberately out of this change: no timeline channel exists yet (audit in
flight); when one lands it will be its own change, and the portfolio report
already models the account side as `listed_without_occurrence`/empty.
