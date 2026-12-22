# Automated identity-resolution policy (2026-12-13)

Operator directive: entity resolution is the catalog's purpose, not a manual
workflow. This document audits where component-level safeguards became
system-wide automation bans, and specifies the resolution policy that
restores the intended pipeline: acquisition → discovery → evidence
aggregation → **automated resolution for well-supported cases** → downstream
propagation, with human review reserved for ambiguous, contradictory, or
insufficiently supported cases.

## 1. Audit: where the restriction came from

The lineage, source documents first:

1. **`docs/plans/raw_requirements.md`** (the user's requirement set all work
   must support): "items matched against sources from other databases (both
   recorded and non recorded items)" — matching is a core requirement; it says
   nothing about manual confirmation.
2. **`docs/research/library/abstention-first-entity-resolution.md`** (the research
   base): defines a THREE-TIER calibrated gate — "θ₁ auto-merge, θ₂
   clerical review, θ₃ auto-non-match" (lines 15, 45, and the recommended
   pipeline step 4: "Calibrated Selective Gate (NP / SCRC)"). Auto-merge at
   calibrated high confidence is PART OF THE RECOMMENDED PIPELINE. The
   document's thesis is anti-false-merge — it even cites Spotify's 45%
   relocation precision as unsafe for auto-merge, i.e., the bar is
   *calibration*, not prohibition.
3. **`ROADMAP.md`**: "A matching name, uploader, tag, source URL, hash, or
   similar-looking image can be evidence, but none of those facts **silently**
   becomes identity" — the operative word is *silently*: a provenance
   requirement (no unrecorded promotion), not an automation ban.
4. **`docs/decisions/research-triage.md`** (2026-11-14): "Rejected: EM/posterior
   auto-merge gates (miscalibration risk)" — correctly rejected the
   *uncalibrated EM-posterior* gate mechanism specifically.
5. **The capability specs** (written per-change during implementation):
   `cross-platform-match-review/spec.md` — "never automatically confirm,
   resolve, or create any identity" (line 348) and its scenario gates;
   `bounded-candidate-lookup/spec.md` — "MUST NOT auto-confirm a candidate
   regardless of score or evidence count" (line 49). **Here the elevation
   happened**: the component safeguard (do not promote raw lookup results
   with uncalibrated scores) hardened "no *silent* promotion" into "no
   automated resolution *ever*, regardless of evidence." The calibrated
   selective gate the research prescribed was never built — the triage
   rejected its unsafe variant, and nothing replaced it with the
   conservative rule-based version.
6. **Implementation**: `MatchReviewService.confirm_*` requires one decision
   row per candidate and the decision ledger
   (`attribution_candidate_decisions`) has no author/policy columns at all —
   there is no mechanism that COULD record a machine decision. 816
   propositions pend; 6 are confirmed (all operator-clicked).

> Historical audit snapshot (2026-12-13): the counts above predate later runs, and the
> "no author/policy columns" finding is superseded — migration 0054 added the
> `decision_provenance` side table with `decision_author IN ('operator','policy')`,
> `policy_version`, `rule_id`, and `inputs_json` when this directive landed
> (archived change `2026-12-14-add-automated-identity-resolution`). The audit is kept
> verbatim as the evidence that motivated the design.


**Conclusion**: the missing piece is not permission but machinery — the
calibrated gate (rule-based, per this directive), evidence materialization
of collected-but-unused signals, and decision provenance. The specs'
"never automatically" clauses are superseded by this directive and must be
amended through the OpenSpec flow as part of this change.

## 2. Audit: signals collected but unused in resolution

Candidate surface today (816 pending): all carry `official_link`; only 62
add `lexical_name`. Shapes: 468 entity→x-handle-reference, 281
entity→pixiv-account, 54 entity→x-account, 13 other.

| Signal | Collected? | Used as candidate evidence? | Gap |
| --- | --- | --- | --- |
| Provider-declared official link | yes (45,972 rows) | yes (`official_link`) | — |
| Lexical name agreement | yes (pass exists) | partially (62 rows) | stale: runs before acquisition materializes profiles; not recomputed |
| Acquired profile metadata (handle, display_name) | yes (account_snapshots; 256/281 pixiv targets) | **NO** | entity-alias vs observed-handle/display agreement is computed nowhere — the murakami_suigun case: pixiv handle `msuigun` + display `村上水軍` match two of the entity's five aliases, invisible to resolution |
| Reciprocal profile links | yes (account_external_links, 1,374) | **NO** | a profile linking back to the artist's other platform page is strong corroboration; consumed only by the discovery scan as new leads, never as evidence on the claiming candidate |
| Portfolio/media overlap | yes (media_occurrences md5s; 4,626 sankaku↔other matches) | **NO** (4 weak rows only) | shared md5s between the entity's attributed works and the target account's platform posts — the butterchalk/d-rex shape |
| Temporal handle windows | yes (snapshots + claim times) | as a *flag* only (468 temporal_uncertainty) | temporal validity gates resolution nowhere; current-vs-historical ownership distinction exists in the bind machinery but is manual |
| Conflict signals | computed in the queue projection | as flags only | conflicts must gate automation (they do gate lanes), but also record as decision context |

## 3. Policy design

Principles: evidence COMBINATIONS, not bare score thresholds (a score
summarizes; it does not decide); explainable rules with named inputs;
conservative — abstain on any doubt; machine decisions are recorded with
policy provenance and are reversible; human decisions outrank machine ones
deterministically.

### Rule set v4 (`resolution-policy-v4`)

**R1 — provider-declared stable profile + alias agreement + no conflicts**
(auto-confirm identity, account targets):
- `official_link` evidence on the candidate (the provider artist record
  declares the profile URL), AND
- the linked account is materialized under a stable platform id with an
  observed snapshot (acquisition confirmed the profile exists today), AND
- alias agreement: the account's observed handle OR display_name matches a
  retained entity name/alias at any lexical-ladder rung (exact →
  NFKC-casefold → separator-normalized → compact), AND
- no conflicts: no same-platform competition for the target, no merge
  conflict, the account is not already a member of a different confirmed
  identity, and no other pending candidate claims the same account from a
  different entity, AND
- temporal validity: the official-link observation is the entity's latest
  for that URL family (not superseded by a newer artist-record reading that
  dropped the link).
- murakami_suigun→pixiv 6756759 is the canonical case: declared link +
  observed handle `msuigun`/display `村上水軍` matching two aliases +
  zero conflicts. The *pixiv web-dialect* profiles that served zero external
  links still qualify — the declaration direction is provider→profile.

**R2 — reciprocal link corroboration** (auto-confirm identity): the target
account's retained external links contain a reference resolving to the
subject entity's own platform record (e.g., the pixiv profile links the
artist's X handle which the entity also claims, or the danbooru artist
page).  The account side joins through the DISCOVERY LEDGER
(`link_observations` with `subject_account_id`): the profile-acquisition
channel's `account_external_links` rows carry `provider-metadata-v1`
canonicalization and never get reference rows, so they cannot resolve —
the discovery scan's re-resolution of the same URLs is the joinable edge.
Reciprocal declaration outranks lexical agreement; conflicts still gate.

**R3 — current handle ownership bind** (auto-bind, handle-reference
targets): the claimed handle is the observed CURRENT handle of an account
whose stable id is retained (latest snapshot handle == claimed handle,
case-insensitive) AND the claim time falls INSIDE the account's observed
handle window.  The window is supporting evidence for a reviewed,
reversible bind — not proof of uninterrupted ownership.  Effect: bind the
reference to the account (same machinery as the reviewed bind); the
retargeted candidate then re-evaluates under R1/R4.

**R4 — historical handle claim** (record, do not resolve): the corroborating
account held the handle only in a past window.  The policy materializes the
temporal-window evidence and leaves the claim for review as TEMPORALLY
UNRESOLVED — the window neither proves nor disproves ownership at claim
time, and the policy never classifies these claims as demonstrated
renames, dead accounts, or squatters.

**R5 — portfolio overlap** (auto-confirm only with another rule's
declaration, never alone): ≥N shared md5s between works attributed to the
entity and the target account's platform posts — declared provider md5s or
file-VERIFIED asset md5s (the verification channel's hashes, for platforms
that declare none, e.g. x). Alone it is supporting evidence (same-artist ≠
same-account); combined with R1 it raises confidence but R1 already
suffices; combined with a bare lexical match it is NOT sufficient
(danbooru/sankaku mirror aggregators make account-level attribution
ambiguous). Record as evidence, never a standalone accept.

**R6 — current profile + differing-value alias agreement** (auto-bind,
handle-reference targets, v2): resolves TEMPORALLY-UNRESOLVED claims
(R4's band) from current-profile evidence when acquisition history is too
thin for a temporal window.  Conditions: exactly one account in history
shows the handle; that account's LATEST handle is the claimed handle
(current ownership); its current display name is a DIFFERING value (the
circularity guard — a squatter showing the bare handle proves nothing)
that matches a retained entity name at a conservative rung (exact or
NFKC); conflicts gate as everywhere.  The claim time may predate the
account's first observation of the handle — young acquisition history is
the normal case, not rename evidence.  Effect: bind; the retargeted
candidate re-evaluates under R1/R2 next run.  Live: 87 of the 235
temporally-unresolved claims qualify.

**R7 — current profile + reciprocal declaration** (auto-bind,
handle-reference targets, v3): the same temporally-unresolved shape,
corroborated by a RECIPROCAL declaration instead of a display-name match
— the sole current handle holder's retained links resolve to one of the
artist's own claimed platform records (the same `account_reciprocal_reference`
join R2's materializer uses, factored so the two cannot drift).  This is
strictly more evidence than R2's confirm (current ownership + reciprocal),
applied to the bind shape; it fires where R6 cannot — real artists whose
display names are annotated past rung reach ('name | commissions open').
The circularity guard for reciprocals is the v4 self-reference
exclusion (below): without it, the account's own profile link "corroborates"
the claim.  Live at v3: 122 of the 148 temporally-unresolved claims
remaining after the v2 apply — of which 97 were later retracted as
self-referential.

**Self-referential reciprocal exclusion (v4, the circularity guard for
R2/R7)**: a link resolving to the account's OWN identity — its
platform's reference for its native id or latest observed handle, or any
reference resolved to the account — restates the claim, not the artist:
a squatter's profile satisfies it exactly as well.  The v2/v3
applications fired on this shape (156 of 232 R2 confirmations, 97 of 122
R7 bindings); v4 excludes it in the SHARED query, and the retraction
pass reverted exactly the unsound subset through policy-authored
append-only rows (156 confirmations retracted to `pending`, 97 bindings
released with provenance) while keeping every genuine declaration.  Both
R2 and R7 now run the LIVE shared query — materialized evidence rows are
append-only, so a rule that read them could fire on a stale circular row
the fixed query would no longer produce.

**R8 — declared link + verified work overlap** (auto-confirm, account
targets, v5): the provider-declared link (the trust anchor R1 rests on)
corroborated by WORK overlap instead of name matching — ≥3 distinct md5s
shared between the entity's attributed works (provider-declared) and the
target account's author-participating posts, the account side
file-VERIFIED by the acquisition channel (x posts declare none, so
verification is the only path to account-side hashes).  The declaration
carries the identity — a faithful mirror satisfies the overlap exactly
as well as the artist, so the works corroborate the declaration rather
than replace it: the same trust shape as R1 with byte-level
corroboration instead of lexical.  Fires where R1's alias agreement
fails (renamed handles) and R2's reciprocal is absent; R5 stays
evidence-only standalone and feeds this rule.  Live at introduction:
dormant (0 accepts over 474 pending) until the x byte-verification
acquisition pass (bead `62s`) lands account-side hashes.


**Conflicts always gate**: same-platform competition, merge conflicts,
ambiguous corroborating accounts, or multiple entities claiming the same
target → no rule fires; the proposition stays in the human queue with the
policy's abstention reason recorded.

**R6 abstention bands (live)**: 233 no account history shows the handle
(the handle was never observed on any retained account — unacquired or
renamed-away), 121 not a handle reference, 3 no differing-value
corroboration.


### Machine decision provenance (schema)

Provenance lives in an append-only `decision_provenance` side table
(migration 0054), keyed by (ledger, decision_id): a row exists only for
non-operator decisions carrying `decision_author` ('policy'),
`policy_version`, `rule_id`, and `inputs_json` (the evidence ids +
observed values the rule consumed) — the ledger row itself is the
operator record. Side-table storage is a replay-safety requirement, not
a taste choice: the repair path rewinds `user_version` and replays the
migration chain, `ALTER TABLE ADD COLUMN` fails that replay ("duplicate
column"), and the 0025/0026/0027/0048 rebuild copy would reset added
columns to defaults on replay — silently relabeling policy decisions as
operator decisions and destroying their evidence after the first live
apply. `CREATE TABLE IF NOT EXISTS` is replay-safe forever. Machine
decisions write through the SAME confirm/bind machinery (identity
membership, component rebuild) so downstream functionality works
unchanged — no provisional state. Reversal: an operator decision on the
same candidate always supersedes (later row wins by the existing
append-only replay). The identity itself remains append-only and
splittable by the existing component machinery.

### Workflow (requirement 7)

`catalog resolve run --policy resolution-policy-v1 [--apply|--dry-run]`:
one command that runs discovery-scan deltas → evidence materialization
(alias agreement, reciprocal links, portfolio overlap, temporal windows)
→ rule evaluation → machine decisions (in `--apply`) or a simulation
report (in `--dry-run`). Wired to run after acquisition passes complete
(the same way the review queue refreshes); evidence never waits for an
operator instruction to exist.

### Validation (requirement 8)

The dry-run reports per-rule counts, representative examples, conflict
abstentions with reasons, and the sampled evidence behind each accept. A
stratified sample (per rule × platform) is presented for operator
validation before bulk `--apply`. Regression cases: murakami_suigun (R1),
butterchalk (R5 as supporting), d-rex (R4 historical: `d_rex_too` alias
bridge confirmed; `D_rex_art` claim must STAY unresolved — dead handle,
historical bio only), plus negatives: an ambiguous handle (two accounts'
history) must NOT bind (R3 abstains), a same-platform competition must
NOT confirm (conflict gate).

## 4. Live dry-run #4 (2026-12-13, report digest `488f52262af97287`)

Over the catalog's 816 pending propositions, after evidence
materialization committed (279 alias_agreement, 472 temporal_window;
idempotent by digest + join):

| Band | Count | Notes |
|------|-------|-------|
| R1 would_confirm | 223 | All pixiv targets; exact-rung alias agreement between acquired profile metadata (handle or display name) and retained entity names. Stratified 10-sample clean (msuigun, metadora, korican_mos, m_tomoyohi, …). |
| R3 would_bind | 4 | Claim time INSIDE the single corroborating account's handle window — supporting evidence for a reversible bind, not proof of uninterrupted ownership. The temporal guard cut 239 naive binds to 4. |
| R4 historical | 235 | Temporally unresolved: the account shows the handle only outside the claim window, so ownership at claim time is neither proven nor disproven — NOT a demonstrated rename, dead account, or squatter. Recorded as evidence, never auto-resolves. |
| abstained_no_rule | 358 | 480 no stable account target (rettiwt/post-first population), 54 no declared link, 57 circular-restate (the squatter guard), 2 same-platform competition (overlaps other bands). |
| R2 reciprocal | 0 | Reciprocal-link materialization found no shared references — the x-profile acquisition channel never materialized external links. Follow-up after apply. |
| R5 portfolio overlap | 0 | Needs account-tag joins; butterchalk's case has no platform posts yet. Follow-up after apply. |

The apply command is gated on the digest of this validated report:
`catalog resolve run catalog-output/catalog.sqlite3 --apply
--acknowledge-dry-run 488f52262af97287`. Zero decisions were written by
any dry-run; the operator's sign-off precedes any apply.

## 5. resolution-policy-v2 application (2026-12-14)

Operator validated v1 and applied it (223 R1 confirms + 4 R3 binds; 213
entity memberships across 210 identities; 593 remained). The follow-up
asks traced R2/R5's zero yield (dead join edge; missing md5 arm), fixed
R2 through the discovery ledger, added R6 for temporally-unresolved
claims, and applied v2 through the integrated `--auto` mode to the
fixpoint (three runs: binds retarget, retargets confirm on the next run):

| Written | Count | Rule |
|---------|-------|------|
| Confirms | 266 | R1 (declared link + independent alias agreement) |
| Confirms | 110 | R2 (reciprocal declaration) |
| Binds | 4 | R3 (claim inside observed window) |
| Binds | 87 | R6 (current profile + differing-value alias agreement) |

Final state: **376 policy decisions + 91 policy bindings**, all with
provenance, all reversible by one operator decision; 237 entity
memberships across 234 identities; 382 candidates confirmed of 822;
**440 pending remain** — 381 handle claims no retained account
corroborates (233 unilateral/never observed, 148 temporally unresolved
without differing-value corroboration) and 51 account-targeted candidates
awaiting reciprocal or hash evidence (beads `62s`, `xux` for the
acquisition follow-ups).

The v3 application then added 122 R7 binds + 122 chained R2 confirms;
the v4 soundness retraction below reverted the self-referential subset
of both.

The remaining queue is genuinely ambiguous or evidence-starved — exactly
the population the human-review surface exists for. Routine operation:
acquisition passes → `catalog resolve run --auto` → review queue for the
abstentions.

## 6. resolution-policy-v4: soundness retraction (2026-12-14)

Post-application audit of the reciprocal rules found the account-side
join admitted SELF-REFERENTIAL links: the account's own profile URL on
its own platform resolves to the very reference the claim asserts, so
156 of 232 R2 confirmations and 97 of 122 R7 bindings were "corroborated"
by a restatement of the claim — a shape a squatter's profile satisfies
exactly as well.  v4 fixes the shared query (self-reference exclusion:
same-platform native-id/latest-handle matches and references resolved to
the account never count), switches R2 to the live shared query
(append-only materialized rows could otherwise keep a stale circular row
fireable), and retracts exactly the unsound subset through the same
reviewed machinery that wrote it — policy-authored append-only rows:
156 confirmations retracted to `pending` (identity components rebuilt
from remaining confirmed candidates), 97 bindings released (their
retargeted candidates returned to the reference-targeted shape).

Post-retraction state: **342 policy confirmations stand** (R1 266,
R2 76 — every one with a genuine cross-platform declaration), **116
policy bindings stand** (R3 4, R6 87, R7 25); 235 entity memberships
across 232 identities; **474 pending** (356 handle claims no retained
account corroborates, 110 account-targeted, 8 without any target); 156
retraction rows + 97 release rows carry full provenance naming the
retracted decision.  The retraction was validated mechanically: the
reclassification used the same fixed query the rules now run, and a v4
`--auto` run over the result fires nothing new (7e531827d1e145f4) — the
genuine decisions were never touched.

## 7. R8 investigation and the x media policy (2026-12-14)

The operator's follow-up: portfolio overlap must be able to CONTRIBUTE to
automatic resolution, not only accumulate as evidence.  The investigation
(read-only, live) found the marginal population: 68 pending candidates
carry a provider-declared link but fail R1 (no alias agreement — renamed
handles) and R2 (no reciprocal); only 4 of their targets have any
author-participating posts, and 0 of the entity-attributed works carry x
source URLs — so the declaration must carry the identity and the works
corroborate it (R1's trust shape, byte-level instead of lexical).

**R8 (v5, sharpened v6)**: official_link + >=3 distinct WORK COMPONENTS
spanning the entity's attributed works and the account's
author-participating posts (account side file-verified) + conflicts gate
→ confirm.  v6 counts components through the work-equivalence machinery
(declared and file-verified byte identity by hash VALUE, work anchors,
reviewed relationships, labels) — never raw md5s, so pages and re-encoded
versions of one work count once.  R5 stays evidence-only standalone and
feeds this rule.  A faithful mirror satisfies the overlap exactly as well
as the artist, so the rule never runs without the declaration.

**The x media policy (bead `62s`)**: the acquisition channel had no
platform policy for x, so every x occurrence failed at planning
(`policy_failure`).  `XMediaPolicy` (`x-media-v1`) admits exactly
`pbs.twimg.com` (photo hosts only; video hosts join after a live capture
shows them), no Referer, fail-closed destination validation.  The
verification pass then byte-verified 42/42 unverified occurrences on
pending-target accounts (69 assets with verified md5s).

**Honest yield**: R5/R8 coverage remains 0 — 0 of the 42 verified md5s
appear as declared md5s anywhere in the catalog (the liked x posts and
the booru-mirrored attributed works are different files; booru re-encodes
are not byte-identical).  The rule and channel are proven end-to-end by
tests and the verification run; activation needs the other side of the
overlap — pixiv work ingestion (`xux`: the artist's own portfolio,
mirrored byte-identically on boorus) or the broader media-harvest
population.  Two account-targeted candidates with genuine reciprocal
declarations stay pending behind the same-platform competition gate
(fail-closed, correct).

## 8. xux probe: pixiv portfolio ingestion, live (2026-12-15)

The pixiv work-ingestion channel existed unbuilt-but-wired: the adapter
already implements LIST_ACCOUNT_POSTS (`catalog metadata
pixiv-account-artworks`) and FETCH_POST (`pixiv-artwork`), and the
pixiv-media download policy (i.pximg.net + app-api Referer) predates this
change.  The live probe found ONE real blocker and fixed it:

- **The single-page occurrence bug**: the App API reports single-page
  works with `meta_pages: []` (empty list), while the captured fixture
  carries `null` — the fallback only caught null, so live detail fetches
  emitted ZERO media occurrences and artwork bytes never reached the
  download channel.  Fixed (`if not page_data`), regression-tested with
  the live shape, and proven live: 12/12 detail fetches then 13/13 byte
  verifications on the probe account.

- **Mirroring confirmed**: 2 of the 13 byte-verified pixiv originals
  match catalog-declared md5s on gelbooru/sankaku mirror posts —
  byte-identical pixiv↔booru mirroring exists in the data model, so R8's
  intersection is real, not hypothetical.

- **Honest activation yield**: 0 R8 confirmations today, and the reason
  is now data, not mechanism.  Of the 7 R8-eligible pixiv accounts:
  5 returned ZERO public works (deleted/migrated/purged accounts —
  their candidates abstain permanently and correctly); the probe
  account's first 12 works share none with its claimed entity's 10
  attributed works; and the two biggest portfolios (89447404, 179+103
  attributed works) sat behind the same-platform competition gate —
  RESOLVED by the identity-aware gate (v6, section 9): both
  representations confirmed to the account under R1.  The remaining
  activation population is the operator-bound media-harvest
  (144,269 candidates): artists whose pixiv originals ARE mirrored
  byte-identically on the boorus their entities are tagged on.

## 9. resolution-policy-v6: identity-aware gates, component counting (2026-12-15)

Operator feedback round (bead `data-processing-hrh`, change
`add-identity-aware-resolution-gates`): two soundness holes, both
measured live before fixing.

- **The competition gate compared raw entity ids**: two provider
  representations of one artist (operator-merged into a confirmed
  identity) blocked each other forever.  Live measurement: 4/4
  competition-gated pending candidates were same-identity claimants, 0
  genuine contests.  Entities 57 (danbooru `butterchalk`) and 58 (e621
  `butterchalk`) ARE one artist — merged by the operator Dec 4 on the
  work-graph candidate (53 byte-identical shared works); "competition
  detection" should trigger duplicate-entity investigation, and the
  investigation concluded: same artist.  v6 resolves claimants through
  CONFIRMED identity membership; symmetrically, a rejection recorded
  through one representation now fails-close confirms through its
  same-identity siblings (both conflict shapes).

- **R8 counted raw md5s**: one 3-page work mirrored page-per-post
  satisfied the 3-work threshold.  v6 counts distinct WORK COMPONENTS
  through the work-equivalence machinery (new read-only
  `WorkComponentIndex`, one build per run), which also gained
  file-verified hash binding — declared and verified md5s of the same
  VALUE join one component (verified-only account posts previously
  never joined any component at all).

Applied live (digest `c527b0050544846f`, `--auto`): both butterchalk
representations resolved to pixiv 89447404 under R1 (the merged artist
now holds its pixiv account); the `@merrowlover` handle claim bound
under R6.  Fixpoint verified.  472 pending remain.

## 10. Entity-to-entity coverage measurement (operator item 3, 2026-12-15)

Work-graph against the expanded metadata: 818 lineages (389 multi-work,
261 with >=3 distinct works; depth: 167 with 5+ works).  Platform pairs
of the deep lineages: danbooru+sankaku 177, danbooru+e621 42,
e621+sankaku 42.  Name agreement among the >=3-work lineages: 217 exact,
5 compact, 2 separator, 37 none.

**The bottleneck is entity materialization, not evidence**: only 2 of
the 261 deep lineages resolve to entities on both sides (the two already
confirmed: butterchalk 53 works, d-rex 5), 11 on one side, and 248 on
neither.  Tag-to-entity link coverage: danbooru 231/6,680 artist tags
linked (the discovery pass creates entities there); e621 3/635; sankaku
0/5,118; aibooru/e926 0.  The 217 exact-name deep lineages are blocked
on entity creation, not on corroboration.

**R9 shape (designed, next unit)**: a conservative entity-to-entity
acceptance — the work-graph pass already creates `same_identity`
entity-entity candidates through the reviewed contracts when both sides
resolve; R9 consumes them: >=3 shared work components (the same
`WorkComponentIndex`) + name agreement at a conservative rung (the
independent attribution channel; rung-independent evidence naming both
raw spellings) + both tags of DIFFERENT platforms (cross-provider, the
lexical ladder never resolves a side alone) + conflicts gate → confirm
entity-entity.  Mirrors collapse into the components they restate, so a
booru pair reposting one artist's 3 works is 3 components only if the
works are 3; faithful mirroring cannot inflate the count (the v6 fix).
Before R9 can fire at scale, the entity-materialization gap must close:
the sunkaku/e621 artist records behind the deep lineages' tags need
fetch or promotion so the tags link to retained entities (the existing
leads/fetch channels; no new bytes required — artist records are
metadata).

**R9 executed (2026-12-16, `resolution-policy-v7`, bead
`data-processing-b60`)**: the materialization ran first — 251 targeted
artist-record fetches through the deep-lineage tags' own id-carrying
leads (danbooru 186/186, e621 65/66, one transient; sankaku's 206
names wait on an artist-fetch adapter that does not exist).  The
work-graph pass moved from 2 to 41 both-sides resolutions and created
37 entity-entity candidates; 36 were R9-eligible (zero conflict-gated)
and all 36 confirmed on the first apply (digest
`44ad37c283fadb1d`), each merging a cross-platform artist pair into
one identity with provenance.  Fixpoint verified.  Standing: 380
policy confirms + 117 policy bindings, 307 entity memberships across
268 identities, 473 pending.

## 11. Sankaku content pilot (operator item 7, 2026-12-17)

**Selection**: 500 posts, one per artist tag, harvest pool only (md5 not
declared on any other platform; the elsewhere-md5 set of 24,125 is the R8
pool and excluded by design).  The pilot is a content-acquisition
experiment, not an identity strategy: these bytes feed no resolution
rule, and R5/R8 are unaffected by them.

**Policy (`sankaku-media-v2`)**: the media request policy admits both
wire-observed signed-CDN hosts, `s.sankakucomplex.com` and
`v.sankakucomplex.com` (the live API's `file_url` returns `s.` for the
broad post population; `v.` persists for some posts).  Version bumped —
a planned item's policy version is part of its staleness contract.  7
new tests: both hosts accepted; untrusted host, scheme, and port
rejected.

**Batch refresh fails — the channel's shape**: run 19 (batched refresh,
then download) verified its first 55 files (157,538,257 bytes; every
md5 declared==verified) and stopped at the CLI's default
`--max-seconds 300`, not the byte cap.  The retry with a proper time
budget (run 20) failed all 445: 384 `policy_failure` (`s.` URLs
302-redirect to `chan.sankakucomplex.com/expired.png`, the provider's
dead-link shape — fail-closed correctly) and 61 `authorization_denied`
(`v.` 403).  Wire probes with the policy's exact headers confirm the root
cause: **signed media tokens die within roughly 25-40 minutes of issuance
regardless of their `e=`/`expires=` parameters** — a URL's own expiry
parameters are not the token's lifetime.  Batch-refresh-then-download
cannot work at any batch size.

**Interleaved per-item (the working shape)**: refresh one post's signed
URL, immediately download and verify that one occurrence, repeat
(55 + 365 + 74 = 494 across run 19 and the two interleaved passes).
Result: **494/500 occurrences verified, md5 declared==verified in all
494, retained bytes 1,499,976,599 (~1.40 GiB, inside the 2 GiB cap;
1.70 GiB received including discarded partials)**; detected types 271
jpeg, 212 png, 8 gif, 3 webp.  The 6 permanent failures are all
`response_too_large`: responses above the 128 MiB per-item ceiling (5
long-form gif, 1 webp; sankaku's payload declares no file size for these,
so the size only manifests on the wire) — bounded and honest, not
retried further.

## 12. R8 account-side verification preserved at component level
(`resolution-policy-v8`, operator review 2026-12-17)

The operator's narrow issue on the R8 component-counting refactor
(v6/§9): the pre-v6 rule counted values in `entity declared_md5
INTERSECT account verified_md5` — the account side demanded bytes
verified by the acquisition channel — while the component version
counted ANY shared component, including md5-declared-only and
structural ones, and its docstring still called the account side
file-verified.  Confirmed by audit (pre-v6 `evaluate_r8` at `cdbae4e`);
the hole was never exploited live (no R8 rows in `decision_provenance`;
dry-run before and after the fix both show 0 accepts, 473 abstentions).

**The fix (preserve, not replace)**: a component counts toward R8 only
when some md5 value it contains is BOTH declared on an entity-side post
AND file-verified on an account-side post — the original combination at
component granularity, so pages and versions still count once but
declared-only or relationship/label-bound overlap never confirms R8.
Those components remain visible to R5 (evidence) and R9 (entity-entity
acceptance, whose name-agreement guard carries its own independence);
R8's wording now says file-verified only when bytes were verified.  New
tests pin both exclusion shapes: three shared declared-only components
and three shared relationship-bound components both abstain while
`WorkComponentIndex` still reports them shared.

## 13. Sankaku materialization: the artist-record door found (2026-12-18)

§10's honest limit — "sankaku's 206 names wait on an artist-fetch adapter
that does not exist" — closed.  The artist IS the provider's artist tag,
and the channel had to be discovered live: the tag-search endpoint
(`GET /tags?name=…&type=1`) cannot serve it — the index knows only display
spellings, case-sensitively (`butterchalk` misses a tag displayed as
`Butterchalk`; displays like `Kgt (Pixiv12957613)` are underivable from
the tagName).  The first batch against that endpoint materialized only
75/206 — every capital-lettered name failed `unavailable`.

**The working channel**: the provider's own tag resolution is
case-insensitive — `GET /v2/posts/keyset?tags=<name>&limit=20` lists the
posts, and each post embeds its full typed tag objects (opaque base62 id,
`tagName`, `name_en`, `name_ja`, `post_count`).  `SankakuAdapter` gained a
`FETCH_ATTRIBUTION` branch (`catalog metadata sankaku-artist <name>`):
one bounded listing, scanned across posts for the artist-type tag with the
exact casefolded tagName; `name_ja` and translations land as aliases; a
name whose listed posts never embed the record fails `unavailable`
honestly (embedded tag records carry `translations: null` — null is
absent, not malformed).  Wire-captured fixture (`sankaku_artists.json`,
butterchalk) + 10 tests pin the contract.

**Materialization executed**: all 206 deep-lineage sankaku names
materialize (75 through the tag-search door + 130 through the keyset
scan + the CLI smoke; 131 of the first batch's failures were display-case
index misses, not absent artists).  Sankaku tag→entity links: 0 → 207
(206 names + the smoke).  Work-graph pass: both-sides resolutions 41 →
271; 233 entity-entity candidates pending.  Resolution apply (v8):
**203 R9 confirmations** (36 → 239 R9 decisions total), memberships 307 →
666 across 268 → 430 identities; fixpoint verified (0 would-confirm,
pending 697 → 494).

**The declared-link floodgate**: the 2026-12-16 danbooru/e621 artist
records and this pass's sankaku entities had never been scanned by link
discovery (last run 2026-12-05).  `catalog discover-links` (run 10:
215,490 scanned, 0 failed, 1,829 new observations — the URL-bearing
artist records resolved to accounts and references) materialized the
`official_link` evidence R1 needs.  The next dry-run: 45 R1 accepts, 3
R2, 34 R3 binds, 6 R7 binds — including butterchalk's danbooru and e621
entities → x account @MerrowLover (candidates 199/203: the artist record
declares x.com/MerrowLover and lists MerrowLover as an alias; the account
snapshot's handle agrees at rung exact).  Applied: the account-side
portfolio validation is the butterchalk/@merrowlover acquisition below.

## 14. X account timeline audit (2026-12-18)

butterchalk's confirmed x account (@MerrowLover, stable id
1749932993085358080) holds zero ingested posts — an acquisition gap, not
evidence of absence (operator review).  The channel audit enumerated every
viable enumeration door:

- **All 3,191 existing x posts entered at one instant** through the
  xarchive bookmark import (run 1) — every network channel since has
  created zero x posts; the x-enrichment passes materialize accounts and
  profiles only, deliberately never posts.
- **FxTwitter `/2/profile/{account}/statuses` is the winner**: zero
  auth, the host the repo has trusted for months, cursor pages ≤100,
  verified live against @MerrowLover (371 statuses, 133 media, author id
  exactly matching the account).  The same afternoon it flapped 500/404
  across seven attempts — the measured profile-backend blind spot — so
  the channel's failure classification (tombstone vs retryable) is part
  of its design (openspec change `add-x-timeline-ingestion`:
  `catalog x-enrich timeline <native_id>`).
- Also measured: Rettiwt guest mode grants upstream User Timeline but
  the repo's wrapper is profile-only and guest credentials throttled
  (2/17); gallery-dl's GraphQL UserTweets needs operator cookies;
  oEmbed is existence-only; the legacy likes DB (q71) is operator-blocked
  and orthogonal (historical handles).

## 15. The 1118 abstentions, bucketed by missing evidence (2026-12-18)

Every pending candidate's per-rule abstention reason, evaluated directly
(`tmp/abstention_analysis.py`).  The population is NOT permanently
unresolved — each bucket names its unblocking acquisition:

| Bucket | Count | Missing evidence | Actionable channel |
|---|---|---|---|
| handle-claims never probed | 879 | no account history for the claimed handle | `catalog x-enrich claims` batches (the pass has probed 466; these are claims newer than the last sweep) + profile lookups |
| handle-claims temporally unresolved | 115 | claim predates the account's current-handle window (renames) | display-name/rename evidence: pixiv web sweeps, artist-record aliases; R6/R7 fire on differing-value corroboration |
| account-targets: alias restates the claim | 52 | the only agreement is the claimed handle itself (squatter guard) | differing-value evidence: artist records with display names (`sankaku-artist`, danbooru/e621 records) |
| account-targets: no declared link | 42 | the subject entity declares no link to the account (danbooru 40, e621 2) | artist-record fetches for URL-bearing records; reciprocal-link probes |
| entity-entity: name guard | 10 | names disagree at conservative rungs | correctly abstaining (collaboration-collision guard) |
| entity-entity: same-platform | 8 | one provider's own records | correctly abstaining (not cross-platform) |
| entity-entity: <3 shared components | 12 | too little shared work evidence | library expansion of the thinner side's portfolio |

The correctly-abstaining buckets (30) are honest limits, not defects.  The
994 handle-claim bucket dominates and is acquisition-addressable today;
the 52+42 account-target buckets need exactly the display-name and
declared-link evidence the artist-record channels now produce.

## 16. Identity portfolio + deliberate harvesting (2026-12-18)

Resolved identities became acquisition-useful (openspec change
`add-identity-portfolio-harvesting`):

- **`catalog library portfolio --identity N`** (offline, read-only): the
  identity's members' works resolved into work components, coverage
  classified per component (`file_verified` / `metadata_only` /
  `listed_without_occurrence`), acquisition-candidate references for
  uncovered components.  butterchalk (identity 2): 493 components —
  3 verified, 341 metadata-only, 149 listed.
- **`download-fresh` became deliberate harvesting**: uncovered work
  components attempted first, then covered components' new
  representations; `--identity` scopes to confirmed identities' members'
  posts; occurrences declaring already-verified MD5s are skipped by
  default (`--include-known-md5` overrides).  The reporting corrected per
  operator review: the summary carries `new_verified_md5s` AND
  `new_work_components` separately (the old `distinct_new_works` counted
  hashes, not works).
- **butterchalk end-to-end**: identity-scoped sankaku harvest — 130,959
  out-of-scope posts excluded, 142 uncovered posts in scope, one
  known-identical occurrence skipped, 5 attempted / 5 downloaded /
  0 failed, 29.5 MB received, **5 new work components** (every download a
  distinct new work).  Portfolio coverage moved 3 → 8 verified
  components — the loop (report → harvest → re-report) closes.
- **Representative sample** (identities 1, 3, 4, 5, 9, 21, 45, 101):
  441 components, 8 file-verified, 432 metadata-only — the harvesting
  runway is large and now quantified per identity.

**The integration loop ran after the harvest** (discover-links run 11:
215,490 scanned, 0 failed; work-graph: 0 new candidates — the 5 harvested
works joined butterchalk's already-resolved sides; resolution apply: 18
more R1 confirmations from the pass's materialized declared-link
evidence; fixpoint verified: 0 would-confirm, 0 would-bind).  Standing:
430 identities, 666 entity memberships, 415 account memberships, R1
decisions 268 → 334.  The loop (portfolio →
harvest → discover → resolve) is closed and repeatable; the timeline
channel's live smoke remains open on the backend's measured flapping
(openspec change `add-x-timeline-ingestion` stays open with its fixture
and smoke tasks).

## 17. Integration fixes and the claims backlog cleared (2026-12-19)

Operator review of the harvesting loop surfaced five integration gaps;
all measured against the live catalog before fixing:

**The fixes**:

- **Image predicate**: X occurrences carry provider-declared kinds
  (`photo`, `animated_gif`), not `image/*` mime spellings — the
  portfolio report and harvest selection filtered ALL 3,401 x photo
  occurrences out.  The shared `_IMAGE_MEDIA_SQL` predicate now admits
  both vocabularies.
- **Authorship roles**: a booru `uploader`'s 44,622 participant rows are
  involvement, not authorship — portfolio and harvest attribution now
  restricts account participation to `author` and `creator` roles only.
- **Progressive resumability**: every completed timeline page saves its
  continuation as a remote checkpoint; a bounded invocation continues from
  the previous stop instead of restarting at the first page.  An
  exhausted timeline switches to incremental `since` mode (only posts
  newer than the newest ingested one).  A reposts-only page is NOT
  exhaustion while a continuation cursor exists.
- **Occurrence convergence**: a post that entered the catalog through
  another channel (the bookmark import) keeps its existing occurrence
  row — the timeline representation converges on the prior row (matched
  by remote URL, then post + media index + photo kind).
- **Dead-occurrence advance**: harvest selection excludes occurrences
  with a recent non-retryable acquisition failure (retryable=0 inside a
  7-day cooldown, the tombstone-cooldown convention) — repeated runs
  advance past permanently dead occurrences instead of re-spending
  refresh and download budgets; past the window the post returns to
  selection so provider-side recovery is re-tested.

**The alternative timeline provider** (no FxTwitter dependency):
rettiwt-api 7.2.0's guest-mode `user timeline` measured live — full
payloads (top-level PHOTO media, ISO createdAt, cursor `next`) on public
accounts, normalized to the same `TimelinePage` both providers share.
Measured limitation recorded honestly: guest credentials do not serve
every account (butterchalk's adult-content account answers an empty list
while a high-volume public account enumerates fully) — an honest empty
page reads as end-of-timeline for THAT pass, never a tombstone.  The
silent `undefined` guest failure stays retryable, never a tombstone.
`x-enrich timeline --source rettiwt` runs the same ingestion pass with
rettiwt's own ledger identity.

**The claims backlog cleared**: all 901 eligible x-handle claims probed
across bounded batches (400 + 400 + 302 + 19 + 300 planned, ~700
requests): profiles resolved and materialized as today-observed account
snapshots with reciprocal-link extraction; 404s keep claims unilateral.
The pass's cooldown semantics (recent resolutions and recent tombstones
are skipped without spending a request) leave a small residual that
future invocations reach as cooldowns expire — the dominant bucket from
the abstention analysis (the 879 never-probed claims) is cleared.

**Remote portfolio enumeration** (the sample identities' pixiv members):
seven bounded `library run` enumerations (3 pages / 90 records each,
630 post summaries total) — previously unknown works enumerated from
remote portfolios through confirmed memberships.  The summaries carry no
occurrences (the listing design: `details_required`), so they await
per-artwork detail fetches before joining the portfolio's coverage view.

**The bounded harvest** (sample identities, danbooru + sankaku):
30 attempted / 30 downloaded / 0 failed, 28.5 MB received, **30 distinct
new work components** — 20 danbooru (8 sample identities scoped,
17,745 out-of-scope posts excluded, 48 uncovered in scope, 2
known-identical skipped) + 10 sankaku (identities 1 and 3 scoped,
130,710 out-of-scope excluded, 380 uncovered in scope, 7
known-identical skipped).  Portfolio coverage moved 8 → 38 verified
components across the 8 sample identities.  The dead-occurrence skip
reported 0 excluded (no permanent failures among the in-scope
occurrences — the first run's dead posts were in butterchalk's scope, not
the sample's).

**The resolution cascade** (claims → discovery → binds → retargeted
confirms): the claims batches' 170 resolved profiles unlocked the handle
claims' temporally-unresolved bucket — the discovery pass (216,557
scanned, 0 failed) materialized the evidence, then the resolution loop
cascaded: 86 R6/R7 binds (98 candidates retargeted to the resolved
accounts) → 63 R1/R2 confirms on the retargeted candidates.  Standing
after the fixpoint (0 would-confirm, 0 would-bind, pending 1100 →
1037): account memberships 415 → 474 (+59), identities with accounts
261 → 296 (+35), identities 430 → 432, R6 decisions 88 → 156, R7 225 →
243, R1 334 → 367, R2 408 → 438 — **149 new policy decisions, zero
manual bindings**.

## 18. Autonomous continuation: detail fetches, harvest batches, loop three (2026-12-19)

The operator deferred review; the pre-approved acquisition loop ran
autonomously (no new decisions).

**Pixiv detail fetches**: 619 of the 630 enumerated summaries detailed
(450 + 169 on the rate-limited retry), 1,338 occurrence rows materialized
with author participants — the sample identities' pixiv portfolios now
carry real coverage.  11 posts fail an adapter validation edge
("unsupported post external reference kind", bead f23: the FETCH_POST
normalize path refuses an external-reference kind those payloads carry;
honest failures, retryable by adapter fix).  175 transient rate-limits
retried clean; the honest failure vocabulary held.

**Seven bounded harvest batches** (identities 1-5, 9, 21, 45, 101 +
butterchalk): 198 attempted / 197 downloaded / 1 failed across danbooru
(3 batches: 20 + 28 + 30 butterchalk), sankaku (3 batches: 10 + 30 + 40
including butterchalk), and pixiv (2 batches: 10 + 30 — the first pixiv
harvest, its occurrences materialized by the detail fetches).  **197
distinct new work components** file-verified, ~559 MB received, every
failure contained.  62 known-identical occurrences skipped by default
(downloading known bytes adds no work).  Portfolio coverage across the
nine identities: verified components 8 → 253 (the +1060 new components
are the detail-fetched pixiv works joining the portfolios).

**The e621 variant fix** (found live): e621 occurrences expose role-named
variants (original/sample/preview) and the harvest's generic `primary`
selection was excluded by the policy as unsupported — 4/4 items failed
before any transfer.  `_variant_key` now selects the occurrence's explicit
role (original > sample > preview; generic primary otherwise), pinned by
tests.  The 4 d-rex posts still block on a separate adapter edge
("post response lacks categorized tags", bead loos — the normalizer
requires categorized tags these posts' responses lack; the strictness is
fixture-contracted, so the fix needs a fixture review).

**Loop three**: the discovery pass (217,316 scanned, 0 failed)
materialized the new evidence; the resolution loop confirmed 34 more R1
candidates (declared-link + alias agreement on the newly materialized
pixiv-account posts).  Standing after the fixpoint: account memberships
474 → 501, identities with accounts 296 → 313, identities 432 → 433,
R1 decisions 367 → 401 — **183 policy decisions today across the three
loops, zero manual bindings**.

**FxTwitter timeline**: still flapping (multiple re-probes, all 5xx —
the backend has been down for two days).  The rettiwt alternative covers
the channel (measured guest limitation on adult-content accounts
recorded); the live-capture fixture stays open on the FxTwitter blocker.

## 19. Work order 2026-12-20: adapter edges closed, resumability hardened, abstention re-measured, corpus report (2026-12-20)

**f23 (pixiv series references) — root cause and fix**: the series
external-reference item emitted `reference_kind: "series"`, a kind the
record contract (`PostExternalReferenceRecord` and the
`post_external_references` CHECK) has never admitted — every
series-bearing artwork's detail fetch failed validation (11 live posts).
The correct reading was already in the contract: `reference_kind`
classifies the reference's nature (`source_url` vs typed `provider_id`);
the series-ness lives in the typed platform reference's
`object_kind='series'` (migration, bead 7jx).  The item now emits
`provider_id` — evidence-only, typed target, correctly excluded from the
search-teaching path.  No schema change.  Regression tests pin the kind and
persist the captured `artwork_in_series` fixture end to end through the
sync service.  Live re-run: all 11 blocked posts detailed — the pixiv
detail batch is 630/630 complete.

**loos (e621 wire migration) — root cause and fix**: e621's post wire
migrated.  The current API serializes a `files` object (meta/original/
sample/preview, sample and preview carrying jpg+webp twins), stats-nested
score/fav/comment counts, and a FLAT `tags` array — every pre-migration
capture and the archived fixtures carry `file`/`sample`/`preview` objects
and categorized tag dicts.  The categorized-tags contract refused all four
first-seen posts of the d-rex harvest.  `_coerce_post_body` rebuilds the
files-object shape onto the legacy container fields before validation
(media/score/duration normalization stays single-path under its existing
validators; the jpg twin is recorded and the webp format twin stays in the
retained raw); flat tags land as honest unknown-category observations in
provider order — the same stance as a missing category on the categorized
wire (sankaku's name-array convention), never invented categories.  The
lookup path coerces identically; malformed files objects fail closed.  The
live capture is retained verbatim as a dedicated fixture suite
(`e621_wire_migration.json`; the shared suite is past its 20 KB cap).
Live re-run: all 4 posts detail-complete, then the bounded harvest
downloaded all 4 — 4 new verified work components.

**Timeline resumability hardened** (operator items 2a-c): checkpoint state
is namespaced by provider (`{"provider": …, "cursor": …}`; SQL
`json_extract` reads only the current provider's own latest state) — a
walk begun under FxTwitter never resumes rettiwt cursors and interleaved
walks keep independent states; the 772 legacy checkpoints carry no
provider key and discard in favor of one idempotent fresh re-walk.  A post
budget interrupting a page mid-way re-anchors the checkpoint to the cursor
that FETCHED the page (the resumed walk refetches it; upserts re-cover the
processed rows) — previously the interrupted page's unprocessed rows were
stranded forever.  Exhaustion is marked only when a fully processed page
carries no continuation cursor — a budget-interrupted final page never
poisons incremental `since` mode.  Four regression tests in the timeline
suite (23 green); the open change's design doc and spec delta carry the
requirement (33/33 specs validate).

**Occurrence-level cooldowns** (operator item 3): a post with ONE
non-retryable occurrence failure was excluded from harvest selection
entirely — every mirror on every other channel condemned for the whole
7-day window.  `_permanently_dead_occurrences` now returns the failed
occurrence ids; selection and the batch loop filter occurrences, not
posts (the batch loop previously re-picked dead occurrences mid-batch —
`_live_occurrences` mirrors the filter there).  A post drops out only when
ALL its occurrences are dead; the metric counts skipped occurrences.
Regression: a two-occurrence post downloads its live mirror while the
dead one spends nothing.

**Abstention re-measured after the X batches** (operator item 4).  The
pending population is 1,003; the §15 baseline was 994/94/30:

| bucket | §15 baseline | now | missing evidence | acquisition channel |
|---|---|---|---|---|
| handle-reference | 994 (879 never-probed / 115 temporal) | 896 (688 / 208) | account history for the claimed handle | `x-enrich claims` batches (never-probed shrank 191 — the batches + cascades resolved 170 and moved the rest to honest temporal or not-found) |
| account-target | 94 | 77 (42 no-declared-link / 35 alias-restates) | the target account declaring the subject's link | profile refreshes of the target accounts (all 42 subjects carry urls — the target side just never declared back) |
| entity-entity | 30 | 30 (10 no-name-agreement / 8 same-platform / 12 below the 3-work threshold) | shared VERIFIED works | the 12 below-threshold pairs are acquisition-addressable (more covered works on both sides) |

The never-probed handle bucket is still the dominant actionable gap (688),
and it remains `x-enrich claims`-addressable; the 208 temporally-unresolved
claims are honestly stuck on historical handle windows (operator review,
never auto-bindable); the 12 below-threshold entity pairs want more
verified works, not more enumeration.

**Marginal acquisition yield** (the operator's ask): claims batches ~24%
resolved per request (170/~700) — expensive but it is the only channel for
the never-probed bucket; the three bounded harvests today ran 115/115
attempted→downloaded, **0 failures, 112 new verified work components**
(butterchalk danbooru 40 + 152 MB, identity-3 pixiv 40 + 33 MB,
d-rex sankaku 35 + 46 MB) — the harvest channel is effectively
exhausting its uncovered tiers at ~100% yield; the pixiv detail fetch
channel reached 630/630 after the f23 fix (11 stragglers cleared at
zero request cost from retained raws — a validation-only re-run).  The
marginal yield ranking: harvests ≫ detail refreshes ≫ claims batches.

**Similarity-corpus report** (operator item 6, change
`add-similarity-corpus-report`): the deferred matching experiments need
copies, versions, and hard negatives identified by stable ids — previously
only a scratch script.  New offline derivation `catalog corpus report`
(`src/media_catalog/projections/corpus.py`): byte-identical cross-platform copies
(hash-value keyed), cross-platform same-work components with differing
hashes (re-encode candidates), version groups, multi-page works, and
per-identity hard-negative pools (distinct components, C(n,2) pairs —
pages of one work never inflate).  First live measurement (post-harvest):
899 verified components; 5 byte-identical copies (danbooru↔pixiv ×3,
aibooru↔sankaku, e621↔gelbooru); 2 version groups; 1 multi-page work;
21 identity pools totaling 20,563 hard-negative pairs (identity 2:
157 components/12,246 pairs; identity 1: 105/5,460; identity 3: 69/2,346).
No model downloads, no GPU inference — the report is the durable,
re-runnable surface; the experiments consume it later.

## 20. Operator feedback round: corpus-prep milestone, integration checks, experiment selection (2026-12-21)

**Integration check 1 — timeline post budgets advance** (operator
suspicion confirmed): repeated calls with a post budget below the page
size did NOT advance — every processed row consumed budget, including the
idempotent re-covers of already-materialized rows, so each resumed call
re-processed the same first row forever.  Proven by a failing test first
(a three-row page walked with four `max_posts=1` calls stuck on row two),
then fixed: the budget decrements only on newly inserted posts
(`5cc0649`).  The interrupted-page re-anchor design is thereby sound —
the walk now traverses.

**Integration check 2 — the 688 never-probed claims reconciled against the
ledger**: 500 are attempted-but-unresolved (each probe ended
`unavailable` — the handle is dead on X today; re-probing inside the
tombstone cooldown is waste), and 188 are genuinely unattempted.  The
188 decompose: 180 are NUMERIC claims whose source URLs are not x.com at
all (dtiblog/mixi/mugimugi author pages misparsed as handle references) —
154 distinct ids with no materialized account; probing them needs a
stable-id account route the claims pass does not have (a candidate new
channel, deliberately not built this round).  The remaining 8 are
off-platform handle spellings (baraag/bsky/tumblr) whose actual x.com
variants were already probed (tombstoned) or are live accounts
(correctly skipped).  Zero genuinely-unattempted x.com handle claims
remain; the claims channel needs no further request spend.

**Candidate framing** (`2a20cd4`): every corpus-report pair now names its
`binding_evidence` (byte identity, or the component's binding kinds);
the negative pools renamed `identity_negative_candidate_pools`.  The
report asserts no equivalence and no true-negative verdicts — candidates
are pending corroboration, review stays the deciding act.

**Experiment-oriented acquisition** (`8ed1aff`,
`download-fresh --selection experiment`): three deterministic tiers —
E1 cross-platform mirrors, E2 corroborated versions, E3 provider-scale
sample pairs (the sample is named explicitly; a completed sample leaves
the tier; the original never re-downloads).  Live behavior found and
handled: danbooru mirrors are byte-identical re-hosts, so the normal
known-identical skip blocked exactly the completion the mode exists for —
the cross-platform tier runs with `--include-known-md5`, where the
download's value is the mirror-side occurrence→asset link, not new
bytes.  Today's runs completed **56 cross-platform mirrors + 58 sample
pairs across danbooru and sankaku** (0 new work components — pair
completion by design); corpus-report categories grew: byte-identical
copies 5→42, cross-platform components 0→15, version components 2→16.

**The harness extension** (`8e905df`, change
`extend-matching-spike-corpus`): `scripts/matching-spike/
corpus_manifest.py` builds the corpus manifest entirely offline from
retained facts — fixture bytes are CAS copies of file-verified assets
(recorded SHA-256 checked at copy), synthetic transforms derive through
the shared `transforms.py` (extracted from `fetch.py`; one
implementation), only pair-participating assets become fixtures.
Every pair carries its binding evidence, a 60-pair per-identity balance
cap, and a seeded work-level calibration/evaluation split (components
never straddle); `measure.py --split` sweeps one set.  Two latent bugs
fixed en route: the transform temporary suffix broke every
extension-inferred PIL save (`X.png.part` → `X.part.png` — the October
fixtures predated the temporary dance, hiding it), and non-image verified
assets are skipped honestly instead of crashing the builder.  The
original manifest re-measures identically (239/212 — regression held).

**Second corpus measurement** (after the experiment harvests; 1,002
fixtures, 869 pairs): `catalog_byte_identical` 45 at phash@8 distance 0;
**`catalog_cross_platform_candidate` 18, ALL at distance 0** — booru
re-encodes are perceptually identical to their originals, visually
corroborating what the labels/relationships bound, while the balanced
271 hard-negative candidates sit at 18/30/42 across 20+ identities; the
third version candidate splits 0/34 — the corroboration burden candidates
carry by design.  Crops again land inside the negative band (min 20 vs
18), extending the crop-blindness conclusion to the balanced corpus.

**Standing after the round**: discovery scanned 217,480 links (534 new
observations, 0 failed), the work-graph pass corroborated 269 candidates,
and the resolution fixpoint held — 0 would-accept, 0 would-bind across
1,003 pending.  Full suite 1,554 green; whole-tree gates green.
