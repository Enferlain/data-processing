## Purpose

Represent cross-platform account and post hypotheses as typed, explainable candidates whose evidence
and human decisions remain reviewable without turning similarity or links into automatic truth.

## Requirements

### Requirement: Account and post candidates remain typed and separate
The system SHALL represent account-to-account identity candidates separately from post-to-post
source or work candidates and SHALL reject candidate endpoints whose object kinds do not match the
candidate type.

#### Scenario: Profile links directly to a Pixiv account
- **WHEN** an X account profile yields a stable Pixiv account reference
- **THEN** the system can create an account candidate without creating a post candidate

#### Scenario: Profile links only to a mutable account handle
- **WHEN** an account profile yields an account reference whose identifier kind is a handle or slug
- **THEN** the reference remains queryable but does not create an identity candidate or materialize
  a target account

#### Scenario: X post links to a Pixiv artwork
- **WHEN** an X post yields a stable Pixiv artwork reference
- **THEN** the system can create a post candidate without claiming that the publishing accounts have the same identity

#### Scenario: Record links to itself
- **WHEN** an account or post yields its own canonical platform URL
- **THEN** the link observation is retained but no self-match or self-relationship candidate is created

### Requirement: Evidence remains independent and explainable
Each candidate SHALL reference one or more immutable evidence items containing its source,
observation, evidence kind, direction, strength, extraction or comparison method and version,
timestamp, and a human-readable explanation suitable for review.

#### Scenario: One link supports two hypotheses differently
- **WHEN** one observed URL supplies account-profile evidence and post-source evidence
- **THEN** each candidate receives a separately classified evidence item with the appropriate subject and claim

#### Scenario: Weak name similarity accompanies a direct link
- **WHEN** a candidate has both a direct stable profile link and similar handles
- **THEN** the two evidence items remain independently visible rather than being collapsed into one opaque score

### Requirement: Candidate scoring is deterministic and non-authoritative
The system SHALL rank candidates using a deterministic versioned scoring policy derived from their
evidence, SHALL expose the score components, and SHALL NOT treat a score threshold as confirmation.

#### Scenario: Recompute with the same evidence and policy
- **WHEN** candidate ranking is repeated with unchanged evidence and the same policy version
- **THEN** the same score and component explanation are produced

#### Scenario: Candidate has a high score
- **WHEN** a candidate receives the highest available evidence score
- **THEN** its review state remains pending until an explicit decision is recorded

### Requirement: Account confirmation creates explicit identity membership
The system SHALL create or extend an identity grouping only after explicit confirmation of an
account candidate and SHALL retain the candidate evidence and decision that justified each
membership.

#### Scenario: Confirm two platform accounts
- **WHEN** a user confirms that an X account and a Pixiv account belong to the same identity
- **THEN** both accounts are linked to an identity with provenance back to the confirmed candidate and decision

#### Scenario: Confirm a stable account reference before enrichment
- **WHEN** a confirmed account candidate targets a recognized platform account ID that has not been fetched
- **THEN** the system creates a metadata-empty discovered account using only the platform and native ID, resolves the reference, and adds membership without fabricating a handle or name

#### Scenario: Potential transitive match
- **WHEN** two confirmed account links would imply an unreviewed third pair transitively
- **THEN** the system does not silently confirm the unreviewed pair

### Requirement: Post review records bounded relationship claims
The system SHALL support confirmed post relationships including sourced-from, same-work, repost-of,
variant-of, and derived-from families, SHALL define every directed relation from the candidate
subject toward its target, and SHALL allow an unknown or unresolved relation instead of forcing a
more specific classification.

#### Scenario: Confirm an upstream source
- **WHEN** a user confirms that a Pixiv artwork is the source of an X post
- **THEN** the system records that the X subject post is sourced from the Pixiv target post without declaring exact byte equality or account identity

#### Scenario: Similar images have uncertain transformation
- **WHEN** evidence suggests that two posts depict the same work but cannot distinguish resizing, editing, progression, or another transformation
- **THEN** the candidate can remain same-work or unresolved without inventing a transformation label

#### Scenario: Provider-observed post relation already exists
- **WHEN** discovery processes a post with an existing quote, reply, or provider-observed repost relation
- **THEN** candidate generation leaves that provider relation unchanged and stores any reviewed cross-platform hypothesis separately

### Requirement: Image evidence does not overstate equivalence
The relationship model SHALL distinguish exact-byte evidence, visual-similarity evidence, technical
variation, meaningful edit or progression, and broader derivative claims, SHALL allow multiple
transformation characteristics, and SHALL NOT interpret hashes or perceptual similarity alone as
proof of authorship or identity. In this change such characteristics SHALL be representational or
manually supplied only; discovery SHALL NOT fetch bytes, calculate hashes, or classify variations.

#### Scenario: Different resolution and encoding
- **WHEN** later verified evidence shows one image was resized and re-encoded from another
- **THEN** the relationship can carry both characteristics without treating the files as the same exact asset

#### Scenario: Progression images
- **WHEN** later evidence supports an ordered sketch-to-final relationship
- **THEN** the relationship can preserve direction and source labels without requiring every possible stage to be predefined

#### Scenario: Offline discovery encounters two media URLs
- **WHEN** discovery observes media URLs that might depict related images
- **THEN** it does not download, hash, perceptually compare, or automatically label their relationship

### Requirement: Review decisions are append-only and reversible
The system SHALL keep pending, confirmed, and rejected candidate state together with append-only
decision history, reviewer-supplied notes, timestamps, and the evidence generation reviewed.

#### Scenario: Reject a false candidate
- **WHEN** a user rejects a candidate with a note
- **THEN** the rejection remains queryable and later discovery does not recreate a new pending duplicate from the same evidence

#### Scenario: Reconsider an earlier decision
- **WHEN** a user changes a confirmed or rejected decision after new evidence appears
- **THEN** a new decision is appended and the earlier decision remains in history

### Requirement: Candidate generation and review are idempotent and queryable
The system SHALL derive stable candidate and evidence identities, preserve manual decisions across
repeat discovery, and provide human-readable and structured commands to list candidates, inspect
evidence, filter by type or state, and record decisions.

#### Scenario: Repeat candidate generation
- **WHEN** unchanged link evidence is processed again
- **THEN** existing candidates and decisions remain intact and no duplicate evidence is created

#### Scenario: List pending post candidates
- **WHEN** a user filters candidates to pending post relationships
- **THEN** account candidates and already decided post candidates are excluded from the result

### Requirement: Provider lookup evidence remains non-authoritative
The match-review system SHALL accept versioned evidence produced by bounded provider lookup while retaining the evidence's query strategy, seed direction, provider observation, and strength classification. Lookup evidence MUST NOT bypass typed candidate rules, stable-ID requirements for account targets, or append-only decisions. A candidate carrying lookup evidence is confirmed either by the automated resolution policy when one of its rules' full evidence combinations holds and no conflict exists, or by an operator decision through explicit confirmation. The resolution policy MUST NOT reverse or overwrite a recorded operator decision; an operator decision on a candidate previously resolved by policy takes precedence through the existing append-only replay and component rebuild.

#### Scenario: Source and hash evidence support one post candidate
- **WHEN** separate bounded lookups connect the same X and booru posts by canonical source URL and exact verified MD5
- **THEN** both evidence records support one stable post candidate and remain independently explainable

#### Scenario: Lookup result repeats after confirmation
- **WHEN** a later lookup observes evidence already attached to a confirmed candidate
- **THEN** the confirmation remains unchanged and no duplicate candidate, evidence, or decision is created

#### Scenario: Weak artist result has no stable account target
- **WHEN** lookup returns only a booru artist tag, alias, uploader, or similar display name
- **THEN** match review does not materialize an account or identity candidate from that result

#### Scenario: The policy abstains where a rejection stands
- **WHEN** a resolution rule's combination would otherwise hold for a candidate pair with a rejected same-identity prior
- **THEN** the conflict gate fails closed and the candidate remains in the human review queue


### Requirement: Candidate scoring is calibrated by family label rates

The versioned candidate-scoring policy SHALL derive each evidence family's
weight from the operator's recorded label distribution for the corresponding
signal family, carrying the family's label count, smoothed empirical rate,
and Wilson 95% interval into the score components. A family whose labels are
majority `different` SHALL contribute negative weight. Evidence families
that restate the same identity fact SHALL combine multiplicatively within
their correlation group, never additively. A policy change SHALL bump the
scoring version, and previously scored candidates SHALL keep the version
they were scored under.

#### Scenario: same-artist agreement alone scores negative

- **WHEN** a candidate's only supporting evidence is shared artist
  attribution and the same_artist label family is majority `different`
- **THEN** the candidate's score is negative and the components record the
  family rate and interval used

#### Scenario: correlated identity evidence compounds

- **WHEN** one candidate is supported by a source-URL reference and by
  same-artist attribution that restates the artist identity carried in that
  URL
- **THEN** the positive members combine as their probabilistic compound —
  never their plain sum — and the negative member discounts the compound
  without ever inflating it

#### Scenario: calibrated family outranks raw strength

- **WHEN** two single-evidence candidates differ only in evidence family
- **THEN** their scores order by calibrated family weight, not by the
  raw strength tier alone

### Requirement: Attribution confirmation resolves references and joins identities
The system SHALL, on explicit confirmation of a same-identity attribution candidate, resolve its
target like an account candidate: a stable-id account reference creates the metadata-empty
account from platform and native id when absent (without fabricating a handle or name), resolves
the reference, and records the account target on the candidate while retaining the reference as
claim provenance. Confirmation SHALL join one identity holding both the subject attribution
entity and the target account as members, with the candidate and decision recorded as membership
provenance; attribution entities SHALL hold membership directly, so two entities confirmed to the
same account share one identity without any social account acting as an intermediary. A
handle-kind reference SHALL NOT confirm: the attempt fails with an actionable diagnostic naming
the temporal handle-resolution path, records nothing, and the candidate stays pending.

#### Scenario: Confirm a stable-id directory claim

- **WHEN** a user confirms a same-identity attribution candidate whose target reference exposes a
  stable native account id not yet in the catalog
- **THEN** the metadata-empty account is created from the platform and native id, the reference
  resolves to it, and one identity holds the attribution entity and the account with the
  candidate and decision as provenance

#### Scenario: Two entities join one identity directly

- **WHEN** two attribution entities on different platforms are each confirmed to the same account
- **THEN** both entities are direct members of one identity alongside the account, and the
  account is a member, not a bridge

#### Scenario: Handle reference defers

- **WHEN** a user confirms an attribution candidate whose target reference is handle-kind
- **THEN** the attempt fails naming the temporal handle-resolution path, nothing is recorded, and
  the candidate remains pending

#### Scenario: Confirmed claim keeps its provenance

- **WHEN** an attribution candidate is confirmed
- **THEN** the candidate retains its target reference and the handle-resolution report continues
  to show the claim with its confirmed state

### Requirement: Attribution confirmation conflicts are recorded and fail closed
The system SHALL detect contradicting evidence before confirming a same-identity attribution
candidate: a rejected decision on another candidate pairing the same attribution entity with the
same account or reference, or the entity and target account already holding memberships in
different identities. Detection SHALL record an append-only conflict row naming the candidate and
the conflict, and the confirmation SHALL fail with the conflict named, leaving the candidate
pending with no decision recorded. Re-reviewing the same candidate after an earlier rejection
SHALL NOT conflict.

#### Scenario: Previously rejected pair

- **WHEN** a user confirms a candidate pairing an entity and account whose pairing was rejected on
  another candidate
- **THEN** an append-only conflict row is recorded, the confirmation fails naming the rejected
  claim, and the candidate remains pending

#### Scenario: Existing identities disagree

- **WHEN** the attribution entity and the target account already belong to different identities
- **THEN** an append-only conflict row is recorded and the confirmation fails without merging the
  identities

#### Scenario: Changing one's mind on the same candidate

- **WHEN** a user confirms a candidate they previously rejected and no other contradiction exists
- **THEN** the confirmation proceeds normally and the earlier rejection remains in history

### Requirement: Attribution membership reverses with the decision ledger retained
Reversing a confirmed attribution candidate SHALL recompute identity membership from the
remaining confirmed candidates, removing the entity's membership and the membership of any
account held only by the reversed claim, while account creation and reference resolution remain
retained facts and every decision remains in the append-only ledger. Identity recomputation SHALL
consider account and attribution confirmations together so that membership on either side is
never orphaned by a merge or reversal on the other.

#### Scenario: Un-confirm empties the identity

- **WHEN** a confirmed entity-account pair is reversed and no other confirmed candidate holds
  either member
- **THEN** both memberships are removed, the emptied identity is deleted, and the decision
  history is fully retained

#### Scenario: Residual component survives

- **WHEN** a reversed candidate's members are also held by other confirmed candidates
- **THEN** only the members losing all support are removed and the residual component keeps its
  identity

#### Scenario: Account-side merge keeps entity membership

- **WHEN** an account confirmation merges an identity that contains attribution entities into
  another identity
- **THEN** the entities remain members of the merged identity

#### Scenario: Confirmed entity is an expansion target

- **WHEN** an attribution entity holds a confirmed identity membership
- **THEN** it remains selectable as an explicit library-expansion target

### Requirement: Attribution candidates target attribution entities directly
The system SHALL support same-identity attribution candidates whose target is another
attribution entity, without any intermediary social account: candidate generation SHALL emit an
entity-targeted candidate when an attribution entity's recognized link observation resolves to
another provider's artist record (an artist-kind stable-id reference resolving to an
attribution entity), retaining the reference when the target is unresolved. Repeated discovery
of a resolved reference SHALL retain the candidate's reference alongside the account or entity
target — the claim provenance — so reference-scoped reversal keeps working. Confirmation of an
entity-targeted candidate SHALL join both entities directly into one identity membership with
candidate and decision provenance, create no account, and detect the same conflict families as
account targets (a rejected prior on the entity pair; the entities already in different
identities), recording conflicts append-only and failing closed. Reversal SHALL recompute the
identity component over account and attribution edges together, exactly as for account
targets. An entity's account-targeted and entity-targeted candidates SHALL coexist. Candidate
rows SHALL NOT be deletable (append-only storage enforcement); corrections flow through review
decisions.

#### Scenario: Cross-provider artist directory listing candidates directly

- **WHEN** an e621 artist entity's URLs include a danbooru artist-record URL and the link pass
  observes it against the retained danbooru entity
- **THEN** a pending same-identity candidate pairs the two attribution entities with the
  observation as evidence

#### Scenario: Re-discovery retains the claim reference

- **WHEN** a candidate's reference resolves (through a reviewed binding or direct resolution)
  and the link pass re-observes the same URL
- **THEN** the candidate keeps its reference column alongside the resolved target, so releasing
  the binding un-targets the candidate instead of stranding a confirmable target

#### Scenario: Confirmation joins two entities without an account

- **WHEN** the operator confirms an entity-targeted candidate and no contradicting evidence
  exists
- **THEN** both entities become members of one identity with the candidate and decision as
  provenance, and no account is created

#### Scenario: Cross-identity conflict fails closed

- **WHEN** the two entities already hold memberships in different identities
- **THEN** an append-only conflict row records the contradiction and the confirmation fails

#### Scenario: Reversal recomputes the component

- **WHEN** an entity-targeted confirmation is reversed
- **THEN** both entity memberships are removed when no other confirmed candidate holds them,
  the emptied identity is deleted, and the decision ledger is retained

#### Scenario: Unresolved artist references retain the reference

- **WHEN** an artist-kind reference targets an artist record not yet in the catalog
- **THEN** the candidate retains the reference as its target and later resolution retargets
  it, like account candidates

#### Scenario: Candidate rows are not deletable

- **WHEN** any deletion is attempted against the attribution candidate table
- **THEN** storage refuses it; candidate lifecycle changes flow through review decisions only

### Requirement: Lexical name agreement produces reviewable evidence
The system SHALL generate reviewable identity evidence from lexical name agreement across the catalog's retained identifiers — provider artist tags, attribution entity names and aliases, and current and historical account handles and display names — using a measured normalization ladder (exact, NFKC-casefolded, separator-normalized, compact) whose keys are always derived alongside the raw spelling and never replace it. Lexical agreement SHALL flow through the existing candidate, evidence, and review contracts — evidence rows naming the rung and both raw spellings, scored under the calibrated policy as weak name evidence. The automated resolution policy MAY confirm a candidate when one of its rules' full evidence combinations holds and no conflict exists; in every other case the evidence SHALL remain reviewable and the candidate SHALL wait for an operator decision. Agreement between different providers over the same normalized key SHALL be reported as cross-provider agreement evidence, distinct from competing same-provider records (ambiguity). External index name hits SHALL record as session-scoped leads with the provider artist-page URL and the index snapshot revision, preserving the index's age and evidence provenance — never bulk-copied into the catalog — and re-running after an index refresh SHALL reproduce the measurement without implementation changes. An artist tag linked to several retained entities SHALL stand for all of them in the identifier pool — one link is never picked arbitrarily — and an artist's active status SHALL be read from the artist record, never from whichever alias name matched.

#### Scenario: A catalog artist tag matches both provider indexes

- **WHEN** the lexical pass probes a catalog identifier whose normalized key hits entries in both the e621 and danbooru artist indexes at the same rung
- **THEN** one lead records per provider with the artist-page URL and snapshot revision, and the measurement reports the pair as cross-provider agreement, not ambiguity

#### Scenario: Same-provider competition is reported as ambiguity

- **WHEN** one normalized key matches several distinct artists on the same provider index
- **THEN** the measurement reports the ambiguity with the candidate count and representative examples, and no lead is silently deduplicated away from review

#### Scenario: Entity-name agreement produces a candidate

- **WHEN** a retained attribution entity's name agrees with another retained entity's name or an account identifier at a rung
- **THEN** an attribution candidate records with evidence naming the rung and both raw spellings, scored as weak evidence, and stays pending until it is resolved by the policy's rules or reviewed

#### Scenario: The ladder never destroys spellings

- **WHEN** names carry qualifiers or provider-specific separators
- **THEN** normalized keys are derived per rung while every output carries the raw spelling, and re-normalizing is idempotent

#### Scenario: Per-rung measurement accompanies every run

- **WHEN** the lexical pass runs
- **THEN** the report carries per-rung pool sizes, hit counts, collisions, ambiguity distributions, candidate and lead yield, and representative examples

#### Scenario: A refreshed index re-measures unchanged

- **WHEN** an artist index re-imports under a new snapshot revision and the pass re-runs
- **THEN** leads and measurements regenerate under the new revision with no matching changes

#### Scenario: A tag linked to several entities stands for all of them

- **WHEN** an artist-category tag carries retained links to two attribution entities and its spelling matches an index artist
- **THEN** the pool item carries both entities, both participate in candidate generation, and no arbitrary single link is selected

#### Scenario: An inactive artist matched through an alias keeps its status

- **WHEN** an inactive index artist is reached through a matching alias name
- **THEN** the recorded lead carries the artist record's inactive status, not the status of the alias row that matched

#### Scenario: The resolution policy confirms a well-supported candidate

- **WHEN** a candidate's evidence satisfies a resolution rule's full combination and the conflict gates pass
- **THEN** the candidate is confirmed through the reviewed-confirm machinery with machine-decision provenance, and no operator action is required


### Requirement: Shared-work portfolio overlap produces reviewable artist-identity evidence

The system SHALL aggregate cross-platform posts that share work identity and carry
artist-category tags on both sides into artist-pair lineages: one lineage per
platform-pair and artist-tag-pair, its corroboration counting DISTINCT works —
never observations, posts, or tag rows — derived from work-equivalence components
(byte-identical declared hashes, equivalence relationships in conclusion statuses,
and reviewed same pair labels; never descent kinds). A lineage whose sides resolve to
retained attribution entities SHALL produce or corroborate `same_identity` attribution
candidates with `artist_pair_lineage` evidence naming the distinct-work count and
both raw tag spellings, rung-independent. Side resolution SHALL use two recorded
channels — retained tag links, and name agreement with entities of the same
platform as the side's tag — and SHALL NOT resolve a side through cross-provider
name matching, which restates the lexical signal instead of independently supporting
it. Artist-identity verdicts SHALL record only through candidate review — never as
work verdicts, never automatically.

#### Scenario: N works over one artist pair produce one lineage

- **WHEN** one artist-tag pair co-occurs across ten byte-identical cross-platform
  works
- **THEN** one evidence row records with a distinct-work count of ten — never ten
  rows — and the candidate it corroborates carries that single lineage row

#### Scenario: Mirror copies collapse into the works they restate

- **WHEN** two posts of the same work exist on one platform, or tag rows are
  copied across a mirror chain
- **THEN** the lineage still counts the work once, and the report carries the
  multi-post work count separately from the distinct-work count

#### Scenario: Collaborations split pairwise without set claims

- **WHEN** a work carries two artists on one platform and one on the other
- **THEN** two artist-pair lineages form, each counting the work once, and the
  evidence components name exactly the two spellings of that pair — never an
  artist-set equality claim

#### Scenario: Single-work lineages surface weak; nothing confirms

- **WHEN** a lineage rests on one distinct work — including a mis-tagged upload
- **THEN** its evidence records as weak, the candidate stays pending, no identity
  membership or pair label is written, and the operator decides

#### Scenario: Name disagreement neither blocks nor aliases

- **WHEN** a lineage's two raw spellings disagree at every rung and its sides
  resolve to retained entities
- **THEN** the evidence still records with both raw spellings; and when the sides
  resolve to no entities, the lineage joins the report-only alias-evidence queue
  — no candidate, no name-inferred link, no verified alias

#### Scenario: Resolution ambiguity blocks creation, never corroboration

- **WHEN** a lineage side resolves to more than one retained entity
- **THEN** no new candidate is created from the ambiguous set, while an existing
  `same_identity` candidate for a pair whose entities both appear in the side
  sets still gains the lineage evidence

#### Scenario: Cross-provider name agreement never resolves a side

- **WHEN** a lineage side's tag spelling matches the name of an entity registered
  on a different platform with no retained link to the side's tag
- **THEN** the side does not resolve through that name match, the cross-provider
  agreement remains lexical evidence for review, and any lineage the side strands
  is reported as unresolved rather than corroborated circularly

#### Scenario: Resolution channels are recorded and reported

- **WHEN** a lineage side resolves through tag links, same-platform name
  agreement, or both
- **THEN** the evidence components and the run report name the channels used, so
  name-channel corroboration stays visible to review

#### Scenario: Equivalent works beyond shared bytes produce lineages

- **WHEN** posts on two platforms depict the same work through a confirmed
  same-work relationship or a reviewed same pair label rather than shared bytes,
  with artist tags on both sides
- **THEN** the lineage forms with the component as one distinct work, and the
  report measures these components separately from the shared-md5 baseline

#### Scenario: Portfolio overlap compounds, never sums, with same-artist evidence

- **WHEN** `artist_pair_lineage` and `same_artist_overlap` evidence co-occur on
  one candidate's evidence rows
- **THEN** the calibrated policy combines them through their correlated group —
  per-kind maximum, compounded positives, additive negative discounts — and the
  post-level same-artist negative calibration remains unchanged

#### Scenario: Work verdicts and artist verdicts stay separate

- **WHEN** the work-graph pass runs
- **THEN** it reads work-identity facts without writing them: no pair label,
  relationship, or work row is created, and no work verdict decides an artist
  identity

### Requirement: Equivalent identity propositions converge on one reviewable candidate

Candidate identity SHALL represent the identity proposition being evaluated — a subject
attribution entity and its target — not the detector that discovered it. Matching passes SHALL
locate an existing `same_identity` candidate for the same proposition before creating one,
in either orientation for entity pairs, and SHALL attach their evidence to that candidate
rather than creating a duplicate row. Newly created candidates SHALL use canonical
proposition keys so that any writer converges on one row per proposition. Convergence SHALL
preserve evidence from every detector on the single row and SHALL NOT change a decided
candidate's state: a rejected or confirmed candidate gains evidence without being re-opened
or re-pended by the matching passes.

#### Scenario: Execution order does not decide convergence

- **WHEN** the lexical pass and the work-graph pass both hold evidence for the same entity
  pair, in either execution order
- **THEN** one candidate row carries both evidence kinds, and no second row exists for the
  proposition

#### Scenario: A URL-claim candidate absorbs lexical evidence

- **WHEN** a link-claim candidate already joins an entity pair and the lexical pass later
  records name agreement for the same pair
- **THEN** the lexical evidence attaches to the existing candidate and no duplicate is created

#### Scenario: Reversed orientation converges

- **WHEN** an existing candidate holds the pair with subject and target swapped relative to a
  new pass's discovery
- **THEN** the new evidence attaches to the existing candidate

#### Scenario: Decided candidates are never re-opened by convergence

- **WHEN** a rejected or confirmed candidate for the proposition exists and a matching pass
  records further evidence
- **THEN** the evidence attaches, the score recomputes, and the review state stays exactly as
  decided until an operator reviews again

### Requirement: Post-decision evidence surfaces reconsideration

When a decided candidate acquires evidence after its latest recorded decision, the review
surfaces SHALL report that fact: candidate detail SHALL carry a reconsideration block naming
the latest decision, the evidence generation at decision time, the current evidence
generation, and whether new evidence has arrived since; candidate listings SHALL flag decided
candidates whose evidence generation exceeds their latest decision's. The signal SHALL be
informational only — nothing re-opens, re-pends, or re-confirms a candidate without an
operator decision.

#### Scenario: New evidence after a decision is visible

- **WHEN** an operator confirms a candidate at evidence generation four and a matching pass
  later attaches evidence raising the generation to five
- **THEN** the candidate detail reports the last decision with its generation, the current
  generation, and a new-evidence-since-decision signal, while the candidate stays confirmed

#### Scenario: Undecided and unchanged candidates report cleanly

- **WHEN** a candidate has no decisions, or its evidence generation equals its latest
  decision's
- **THEN** the reconsideration block reports undecided or unchanged without implying action

### Requirement: Matching measurements cover the full population

Matching passes SHALL measure the full eligible population on every run regardless of lead or
candidate budgets: limits gate recording and creation only, never measurement, and a run that
stops creating SHALL still report complete population counts with its stop reason. Report
counts that bound display SHALL distinguish the complete total from the shown examples, and
queue reports SHALL carry the complete eligible total independently of how many entries are
displayed.

#### Scenario: A candidate limit does not truncate population statistics

- **WHEN** a matching run reaches its candidate budget mid-population
- **THEN** the report still counts every lineage, name-agreement class, resolution outcome,
  and queue member it would have counted unbudgeted, alongside the stop reason

#### Scenario: The alias-evidence queue reports its true size

- **WHEN** more name-disagreement lineages reach no retained entity than the display bound
- **THEN** the report carries the complete eligible total with the bounded shown examples
  distinguished from it
