# Design: Artist dossier

## Context

Every artist fact lives behind a different surface today. The dossier is one
read-only composed query over them — `catalog artist-dossier <catalog> <entry>
--json` — following the `match-show` shape (a per-subject query command, not a
batch export projection), because the subject is one artist, not a row class.

## Decisions

### D1 — One resolution core: entry → artist cluster → dossier or choices

Every entry parses to a set of **artist anchors** (account ids and attribution
entity ids). Anchors expand through confirmed identity membership
(`identity_accounts`, `identity_attribution_entities`) into **clusters** —
each cluster is one artist: its member accounts + member entities. Identity
expansion uses union-find over confirmed same-identity candidate edges (the
same component rule `rebuild_identity_component` writes); membership is
single-parent by schema, so cluster = the identity's member set, or the lone
anchor when no identity exists.

- Exactly one cluster → the composed dossier.
- More than one → `{"status": "ambiguous", "choices": [...], "choice_count":
  N}` — one labeled choice per cluster (names, platforms, ids, and the
  `account:`/`attribution:`/`identity:`/`tag:` refs that would select it),
  mirroring the expansion plan's choices contract. Never a silent pick.
- Zero → `{"status": "not_found"}`.

The six entry points:

| Entry | Anchors from |
|---|---|
| `account:<id>` | the account |
| `attribution:<id>` | the provider artist record (entity) |
| `tag:<id>` | `attribution_tag_links` for the tag |
| `identity:<id>` | all members of the identity |
| `work:<id>` | per-post attribution of the work's member posts |
| free text | the lexical ladder over entity names and account handles |

Name entries resolve at the STRONGEST rung with hits (exact → compact, the
vqv ladder): weaker rungs never dilute a stronger hit set, and a multi-cluster
hit set is a choices response, not a merge. Work entries reuse
`_work_member_post_ids` (attribution.py:150) and compose per-post attribution
from `_participants` + `_tag_implied` (attribution.py:217/248) — the same
resolution the disagreements projection uses; multi-artist works therefore
return choices.

### D2 — Sections derive from cited tables only; every section names them

The dossier is a projection: no new truth, no writes, only SELECTs (the
read-only contract is enforced by construction; the command performs zero
INSERT/UPDATE/DELETE). Each section carries a `sources` list naming the
tables it derives from — the operator's provenance requirement made
structural:

- `identity` — identities, identity_accounts, identity_attribution_entities,
  the confirming candidates/decisions (member rows keep
  account_candidate_id/decision_id, attribution_candidate_id/decision_id).
- `names` — attribution_names (primary/alias/other/group with observed_at);
  account_snapshots handles + display names (current AND historical).
- `entities` / `accounts` — the cluster's member provider records and
  accounts with platform, native ids, availability.
- `presences` — attribution_urls per member entity (url, kind, observed_at);
  platform_references `object_kind='artist'` matched on
  (platform_id, native_identifier) — the provider record references; member
  accounts' platform + native id.
- `works` — attributed posts (post_tags → attribution_tag_links to member
  entities; post_participants for member accounts) and their DISTINCT works
  (works.origin_post_id + work_representations), with work kinds and
  representation counts; bounded with exact totals.
- `related_works` — pair_labels verdicts among attributed posts,
  post_relations `parent_of`, same_work/variant relationships touching the
  artist's works, and pools (post_pool_observations per attributed post).
- `candidates` — attribution_match_candidates where a member is subject or
  target (either orientation), with state, score, evidence kinds; plus
  `disagreements`: retained `reposted_from`/`same_work` relationships whose
  ends carry attribution that is NOT joined by the artist's confirmed
  identity (the attribution-disagreements rule, scoped to this artist).
- `expansion` — `plan_library_expansion` per member anchor: the plan's
  choices, selected target, `executable`, estimate — the existing planner,
  composed; `network_requested` stays false (planning is offline).
- `coverage` — discovery_artist_leads whose artist_name matches the
  cluster's names (per provider, with promotion status via
  discovery_lead_promotions), and per member account/post the latest
  discovery_search_attempts rows; presences with no attempt row are the
  unprobed list. Member entities with no lead and no promotion surface as
  retention gaps.

List-valued sections cap at `--limit-per-section` (default 50) with exact
totals retained.

### D3 — CLI family, match-show conventions

`catalog artist-dossier <catalog> <entry> [--limit-per-section N] --json`
registers in the ingest family's neighborhood (a new command in
`cli_commands/` wired through `FAMILIES`); the executor opens
`CatalogDatabase` exactly like `match-show` (the live catalog exceeds the
read-only snapshot limit; the contract is enforced by the module issuing only
SELECTs) and returns `{"catalog", "entry", "status", ...}`.

### D4 — The live demonstration is the workflow test's subject

The operator's round-2 direction (functionality first, then the dossier, with
an offline booru-to-booru identity demonstration independent of q71):

1. Confirm the d-rex pair through the NORMAL review surface:
   `catalog match-review ... attribution:3 --decision confirm --note
   "operator: exact-rung lexical agreement + portfolio overlap across 9
   distinct shared works"` — a reviewed decision with recorded basis, no
   automation.
2. `match-show attribution:3` reports the identity and both member entities.
3. The dossier renders the merged artist from EVERY entry point — the two
   `attribution:` refs, the `name:d-rex` entry, the e621 `tag:` entry (whose
   two linked entities were ambiguous pre-confirmation and are one cluster
   post-confirmation), and the identity ref.
4. The expansion section shows executable plans from both representations.

Workflow tests pin the path: confirmation joins the representations;
membership renders in the dossier; ambiguity returns choices; the surface is
read-only (row counts unchanged). The X bind→confirm→release path stays
q71-gated and untouched.

## Risks / trade-offs

- **Per-member expansion planning cost**: the planner is offline and
  deterministic, and clusters are small (d-rex: two entities); the section
  runs once per member anchor. Capped clusters keep it bounded.
- **Name matching breadth**: free-text entries resolve at the strongest rung
  with hits; compact-rung matches reaching multiple clusters return choices —
  the safe failure mode the bead demands.
- **No independent truth**: every field is a copy with provenance; a section
  with no rows is an empty list plus its sources, never a placeholder.

## Testing strategy

- Resolution: each entry kind resolves; identity expansion merges member
  anchors; name/tag/work ambiguity returns choices with selection refs;
  not-found entries report cleanly.
- Composition: every section populated from seeded fixture rows with sources
  cited; totals exact under the section cap.
- Read-only: table counts identical before/after a dossier build.
- Workflow (the demonstration): confirm → both `attribution:` entries and the
  `name:`/`tag:` entries render one merged cluster; candidates section shows
  the confirmed pair; expansion section executable from both members.
- Live: d-rex and butterchalk dossiers render (butterchalk as the
  unretained-artist case: no entity, tag-anchored works and coverage gaps).
