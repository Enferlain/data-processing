## MODIFIED Requirements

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

## ADDED Requirements

### Requirement: Harvest selection prioritizes uncovered works and honors identity scope

The interleaved operation's post selection SHALL be deliberate harvesting rather
than bare post-id order: posts whose unverified image occurrences belong to
work components with no file-verified occurrence anywhere in the catalog
(uncovered components) SHALL be attempted before posts whose occurrences are
new representations of already-covered components; within each tier the order
SHALL be deterministic. When identity scoping is requested, selection SHALL
restrict to posts attributed to or participated in by the named confirmed
identities' members, and a post outside the scope MUST NOT be attempted. An
occurrence whose declared MD5 matches an already file-verified MD5 SHALL be
skipped by default with a reported count, because downloading known-identical
bytes adds no work; the operator MAY explicitly include them. Skips and
exclusions SHALL be reported with their reasons.

#### Scenario: Uncovered components are attempted first

- **WHEN** the selection pool contains posts of uncovered components and posts
  of components already file-verified on another platform
- **THEN** the operation attempts the uncovered components' posts before the
  covered components' new representations, within the configured budgets

#### Scenario: Identity scope restricts the harvest

- **WHEN** the operator scopes the operation to one or more confirmed
  identities
- **THEN** only posts attributed to those identities' member entities or
  participated in by their member accounts are selected, and every other post
  is excluded with a reported reason

#### Scenario: Known-identical occurrences are skipped by default

- **WHEN** a selected post's only unverified image occurrence declares an MD5
  that is already file-verified in the catalog
- **THEN** the operation skips downloading it by default, counts it as
  known-identical, and the operator can include such occurrences explicitly

#### Scenario: Selection is offline and deterministic

- **WHEN** the same catalog state produces two selection passes
- **THEN** both passes produce the same post order and skip classification
  without any provider request
