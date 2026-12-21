## Purpose

Defines explicit, bounded, resumable acquisition of selected remote media into verified content-addressed storage while preserving source provenance and operational evidence.

## Requirements

### Requirement: Acquisition is explicit and selection-scoped
The system SHALL acquire remote bytes only through an explicit acquisition operation over selected catalog media occurrences or their named variants. Selection SHALL be either an explicit list of occurrence and variant references, or an expansion-plan-scoped selection that resolves occurrences offline from a committed library expansion plan's associations under a fixed criteria set — variant, availability, eligibility, and item limit. Metadata synchronization, discovery, import, and read-only query operations MUST NOT trigger media downloads.

#### Scenario: Plan selected occurrences without network activity
- **WHEN** a user plans acquisition for a bounded set of occurrence identifiers
- **THEN** the system reports the eligible variants, exclusions, estimated known sizes, and applicable limits without issuing media requests or changing managed storage

#### Scenario: Plan from a committed expansion without identifier translation
- **WHEN** a user plans acquisition scoped to a committed library expansion plan using the fixed criteria (variant and availability)
- **THEN** the system resolves the eligible occurrences and variants from the expansion's committed associations offline, reports inclusions, exclusions with reasons, and limits, and issues no media request

#### Scenario: Expansion-scoped selection stays bounded
- **WHEN** an expansion-scoped selection would exceed the configured item limit
- **THEN** planning applies the documented limit and reports which eligible occurrences were excluded by it

#### Scenario: Metadata synchronization remains metadata-only
- **WHEN** remote metadata synchronization creates or updates an occurrence with downloadable URLs
- **THEN** the system persists the metadata without fetching those URLs or creating an acquisition run

### Requirement: Plans resolve stable catalog targets
An acquisition plan SHALL identify every target by stable catalog identifiers and SHALL record the selected remote variant, request-policy identity, and relevant source observation. Execution MUST reject targets whose material acquisition inputs changed after planning unless the user creates or explicitly refreshes the plan.

#### Scenario: Stale planned target is rejected
- **WHEN** an occurrence's selected URL, variant identity, or provider request policy changes after a plan is created
- **THEN** execution records a stale-target outcome without requesting the superseded target

#### Scenario: Already linked content is excluded
- **WHEN** a selected occurrence is already linked to an asset satisfying the same verified source claim
- **THEN** planning marks the item as already satisfied and execution does not download it again

### Requirement: Acquisition work is bounded and durable
The system SHALL persist acquisition runs, items, and individual attempts with durable states and SHALL enforce configured limits for item count, response bytes, total run bytes, attempt count, elapsed time, and concurrency. An interrupted run MUST remain inspectable and eligible items MUST be safely resumable or retryable.

#### Scenario: Run byte budget is reached
- **WHEN** completing another response would exceed the run's configured byte budget
- **THEN** the system stops starting new transfers, preserves completed results and safe partial state, and records a budget-exhausted outcome

#### Scenario: Process interruption leaves durable state
- **WHEN** the process stops after an attempt begins but before the item reaches a terminal state
- **THEN** a later inspection identifies the interrupted attempt and the item can be resumed or restarted according to its validated transfer state

#### Scenario: Repeated execution is idempotent
- **WHEN** the same completed plan or run is executed again
- **THEN** the system does not duplicate assets, occurrence links, completed attempts, or published CAS bytes

### Requirement: Provider request policies are explicit and secret-safe
Every transfer SHALL use a versioned provider request policy that defines allowed schemes, source hosts, redirect hosts, required non-secret headers, authorization behavior, and retry classification. The system MUST validate every redirect hop and MUST NOT persist credentials, bearer tokens, cookies, signed query values, or other configured secrets in plans, database records, logs, or user-facing reports.

#### Scenario: Pixiv media request uses its provider policy
- **WHEN** a selected Pixiv occurrence requires a provider-specific referer or authorization recipe
- **THEN** the transfer applies the current Pixiv policy at request time while the persisted item contains only the policy identity and redacted source information

#### Scenario: Redirect leaves the allowlist
- **WHEN** a media response redirects to a scheme or host not allowed by the selected provider policy
- **THEN** the system stops before requesting the disallowed target and records a non-retryable policy failure

#### Scenario: Failure output is redacted
- **WHEN** a request containing credentials or a signed URL fails
- **THEN** persisted and displayed failure evidence identifies the source safely without exposing secret headers or sensitive query values

### Requirement: Partial transfers are resumed only with remote validation
The system SHALL retain bounded partial-transfer state for retryable interruptions. It MUST resume with a byte range only when the remote representation can be validated against recorded response validators and the server honors the requested range; otherwise it SHALL discard or quarantine the unsafe partial and restart from byte zero.

#### Scenario: Validated range resume succeeds
- **WHEN** a partial transfer has a strong validator and the server returns a matching partial response for the expected byte offset
- **THEN** the system appends the response and verifies the complete byte stream before publication

#### Scenario: Validator changes during resume
- **WHEN** the server's validator or returned content range does not match the recorded partial state
- **THEN** the system does not combine the representations and restarts or records a source-changed outcome

#### Scenario: Server ignores the range request
- **WHEN** a resume request receives a full response instead of a valid partial response
- **THEN** the system replaces the partial transfer from byte zero rather than appending the full response

### Requirement: Remote bytes pass bounded staging and inspection
The system SHALL stream responses into catalog-owned staging while enforcing response-size and inspection limits. It SHALL compute verified SHA-256 and MD5 digests and SHALL detect MIME type, dimensions, frame count, and the configured perceptual fingerprint when supported. Unsupported but otherwise permitted media MAY be retained as exact-only assets with an explicit inspection classification.

#### Scenario: Response exceeds its byte limit
- **WHEN** headers or streamed bytes exceed the configured item limit
- **THEN** the transfer stops, no asset is published, and bounded failure evidence is retained

#### Scenario: Supported image is inspected
- **WHEN** a complete supported image passes staging and inspection
- **THEN** its verified exact hashes and detected media properties are available before CAS publication

#### Scenario: Permitted media cannot be perceptually inspected
- **WHEN** a complete permitted file type cannot produce a configured perceptual fingerprint
- **THEN** the system may publish it as exact-only while recording the inspection limitation

### Requirement: Declared and verified claims remain distinguishable
Provider-declared hashes, sizes, MIME types, and dimensions SHALL remain source assertions with provenance and MUST NOT be overwritten by locally verified values. The system SHALL compare compatible declared and verified claims and SHALL classify mismatches before linking the asset as a successful acquisition.

#### Scenario: Provider MD5 matches verified bytes
- **WHEN** a provider-declared MD5 equals the locally computed MD5
- **THEN** both the declared assertion and verified fingerprint remain queryable and the item records a matched verification result

#### Scenario: Provider hash does not match
- **WHEN** a compatible provider-declared exact hash differs from the locally computed value
- **THEN** the system preserves both values, does not report the acquisition as successfully verified, and quarantines the staged content or records equivalent retained evidence according to policy

### Requirement: Publication uses the managed CAS contract
Only complete, policy-compliant, verified staged content SHALL be published into managed content-addressed storage. Publication SHALL preserve the existing immutable SHA-256 layout, collision and integrity checks, root locking, durable directory synchronization, and descriptor-relative path protections.

#### Scenario: Identical bytes already exist
- **WHEN** verified downloaded bytes have a SHA-256 already present and valid in the CAS
- **THEN** the system reuses the existing asset and location without replacing or duplicating the stored bytes

#### Scenario: Existing CAS target is inconsistent
- **WHEN** the expected CAS target exists but fails identity or byte verification
- **THEN** publication fails closed and the occurrence is not linked to the inconsistent target

### Requirement: Successful acquisitions preserve provenance and link idempotently
After durable CAS publication, the system SHALL upsert the verified asset, managed location, fingerprints, source provenance, and occurrence-to-asset association in a recoverable transaction. Reconciliation MUST repair a publication that succeeded before a database interruption without redownloading valid bytes.

#### Scenario: Publication succeeds before database interruption
- **WHEN** CAS publication completes but database persistence is interrupted
- **THEN** a later retry recognizes the valid CAS object and completes the catalog records without downloading the media again

#### Scenario: Occurrence already links to the asset
- **WHEN** persistence repeats for an existing occurrence and verified asset association
- **THEN** the association remains singular while new attempt provenance can still be inspected

### Requirement: Operators can inspect and retry acquisition outcomes
The CLI and query API SHALL expose redacted plans, run summaries, per-item states, bounded attempt evidence, current retry eligibility, and links to resulting catalog asset identifiers. Users SHALL be able to retry eligible failed or interrupted items without including successful or non-retryable items unless explicitly requested.

#### Scenario: Inspect a mixed-outcome run
- **WHEN** a run contains completed, quarantined, policy-failed, interrupted, and budget-deferred items
- **THEN** its summary reports deterministic counts and each item exposes its outcome and safe next action

#### Scenario: Retry eligible failures
- **WHEN** a user retries a run using the default retry selection
- **THEN** only retryable failed or interrupted items are attempted and prior attempt evidence remains unchanged

### Requirement: External download tools cannot bypass verification
Files or URLs supplied by an optional external downloader bridge SHALL enter through a documented import or staging boundary and MUST satisfy the same limits, verification, provenance, quarantine, CAS publication, and idempotent linking requirements as native transfers.

#### Scenario: gallery-dl-produced file is imported
- **WHEN** a future gallery-dl bridge supplies a completed file for a selected occurrence
- **THEN** the catalog treats the file as unverified input and does not link it until the normal verification and publication contract succeeds

### Requirement: e621 media acquisition uses a dedicated provider policy
Explicit acquisition of e621 occurrences SHALL use a versioned e621 request policy that accepts
only returned HTTPS original, sample, or preview URLs on verified provider media hosts, sends the
required descriptive User-Agent and referer if applicable, validates every redirect before
following it, and preserves declared original-file claims only for the original variant.

#### Scenario: Download returned original
- **WHEN** an acquisition plan selects an available e621 original variant
- **THEN** the request uses the e621 policy, verifies bytes through the existing staging and CAS flow, and compares the resulting MD5, size, MIME type, and dimensions with original-file claims where available

#### Scenario: Download sample or preview
- **WHEN** a sample or preview variant is selected
- **THEN** the system records locally verified facts for that representation without applying the original file's declared MD5 or size to it

#### Scenario: Returned URL is absent or host is not allowlisted
- **WHEN** the selected variant has a null URL or its destination or redirect leaves the installed e621 host policy
- **THEN** planning or execution fails before requesting the untrusted destination and records a bounded policy outcome

#### Scenario: Metadata synchronization stays media-free
- **WHEN** e621 metadata exposes original, sample, and preview URLs
- **THEN** no media request occurs until the user separately creates and executes an acquisition plan

### Requirement: Signed-URL channels interleave refresh and download per item
The system SHALL provide an explicit batch acquisition operation that, for one selected platform, interleaves metadata refresh and media download at item granularity: for each selected post with an unverified image occurrence, the operation refreshes that post's metadata through the platform's metadata adapter and, when the refresh completes, immediately plans and executes acquisition for one unverified image occurrence of that post before refreshing the next post. The operation MUST NOT batch-refresh multiple posts before downloading. Selection SHALL be the platform's posts with unverified image occurrences in the order defined by the harvest-selection requirement, bounded by configured item, byte, and time budgets, and SHALL skip posts whose image occurrences are all already verified without issuing a refresh request. A per-item failure MUST NOT stop the batch. The operation's summary SHALL report both distinct newly file-verified MD5 values AND distinct work components that gained their first file-verified occurrence through this operation, as separate counts.

#### Scenario: Each download rides its own fresh URL
- **WHEN** the operation processes a post whose signed URLs were refreshed
- **THEN** the occurrence's download is planned from the refreshed metadata before any other post is refreshed, so the transfer happens inside the same token window as its refresh

#### Scenario: Already-verified posts are skipped without refresh spend
- **WHEN** a post's image occurrences are all linked to verified assets
- **THEN** the operation skips the post without issuing a metadata refresh or media request, and repeated invocations advance to unprocessed posts

#### Scenario: One dead item never stops the batch
- **WHEN** one post's refresh fails or its download exhausts its per-item attempts
- **THEN** the operation records that item's failure through the standard run ledgers and continues with the next post

#### Scenario: Budget boundary stops the batch durably
- **WHEN** the configured item, byte, or time budget is reached between items
- **THEN** the operation stops starting new items, and completed items remain verified and inspectable through the standard acquisition run records

#### Scenario: The summary reports works, not only files
- **WHEN** the batch completes with occurrences verified
- **THEN** the summary reports downloaded occurrence counts, the count of distinct MD5 values newly file-verified by this operation, and the count of distinct work components that gained their first file-verified occurrence through this operation, as separate numbers — mirrored or re-encoded copies of an already-verified work inflate the file and hash counts but never the work-component count

### Requirement: Harvest selection prioritizes uncovered works and honors identity scope
The interleaved operation's post selection SHALL be deliberate harvesting rather than bare post-id order: posts whose unverified image occurrences belong to work components with no file-verified occurrence anywhere in the catalog (uncovered components) SHALL be attempted before posts whose occurrences are new representations of already-covered components; within each tier the order SHALL be deterministic. When identity scoping is requested, selection SHALL restrict to posts attributed to or participated in by the named confirmed identities' members, and a post outside the scope MUST NOT be attempted. An occurrence whose declared MD5 matches an already file-verified MD5 SHALL be skipped by default with a reported count, because downloading known-identical bytes adds no work; the operator MAY explicitly include them. Skips and exclusions SHALL be reported with their reasons.

#### Scenario: Uncovered components are attempted first

- **WHEN** the selection pool contains posts of uncovered components and posts of components already file-verified on another platform
- **THEN** the operation attempts the uncovered components' posts before the covered components' new representations, within the configured budgets

#### Scenario: Identity scope restricts the harvest

- **WHEN** the operator scopes the operation to one or more confirmed identities
- **THEN** only posts attributed to those identities' member entities or participated in by their member accounts are selected, and every other post is excluded with a reported reason

#### Scenario: Known-identical occurrences are skipped by default

- **WHEN** a selected post's only unverified image occurrence declares an MD5 that is already file-verified in the catalog
- **THEN** the operation skips downloading it by default, counts it as known-identical, and the operator can include such occurrences explicitly

#### Scenario: Selection is offline and deterministic

- **WHEN** the same catalog state produces two selection passes
- **THEN** both passes produce the same post order and skip classification without any provider request

### Requirement: Experiment-oriented selection completes corroborated pairs

The system SHALL provide an explicit experiment-oriented selection mode for the
interleaved acquisition operation, alongside the normal missing-work harvest.
The mode is offline selection over retained facts and SHALL prioritize posts
whose acquisition would complete a similarity-experiment pair class, in
deterministic order: (1) unverified posts on the selected platform whose work
component holds a file-verified member post on another platform (real-world
cross-platform pairs); (2) unverified posts whose component is bound by
reviewed equivalence evidence (an operator same label or a retained
equivalence relationship) and holds a file-verified member anywhere
(corroborated version pairs); (3) posts holding a file-verified original
representation whose sample variant has no completed acquisition
(provider-scale pairs) — for these the operation SHALL select the sample
variant rather than the original. The mode SHALL honor the same item, byte,
time, identity-scope, and terminal-failure budgets as the normal harvest,
SHALL report which experiment tier each attempted post came from, and SHALL
change no other selection behavior when not requested.

#### Scenario: Cross-platform mirror completes a real-world pair

- **WHEN** experiment-oriented selection runs on a platform holding an unverified
  post whose component has a file-verified member post on another platform
- **THEN** the post is selected in the cross-platform tier, and its successful
  acquisition gives the component file-verified representations on both platforms

#### Scenario: Reviewed equivalence drives a corroborated version pair

- **WHEN** an unverified post's component is bound by an operator same label or a
  retained equivalence relationship to a file-verified member
- **THEN** the post is selected in the corroborated-version tier

#### Scenario: Sample variant is preferred for provider-scale pairs

- **WHEN** a post's original representation is file-verified and its occurrence
  exposes a sample variant with no completed acquisition
- **THEN** experiment-oriented selection targets the sample variant, and the
  original is not re-downloaded

#### Scenario: Experiment mode stays bounded and reports its tiers

- **WHEN** the experiment-oriented selection would exceed the configured item,
  byte, or time budgets or the identity scope
- **THEN** the operation stops at the budget like the normal harvest and the run
  report names the experiment tier of every attempted post

#### Scenario: Normal harvest is unchanged when the mode is not requested

- **WHEN** the interleaved operation runs without the experiment-oriented mode
- **THEN** selection is exactly the normal missing-work harvest tiers
