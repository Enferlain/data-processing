## ADDED Requirements

### Requirement: Signed-URL channels interleave refresh and download per item

The system SHALL provide an explicit batch acquisition operation that, for one
selected platform, interleaves metadata refresh and media download at item
granularity: for each post with an unverified image occurrence, the operation
refreshes that post's metadata through the platform's metadata adapter and,
when the refresh completes, immediately plans and executes acquisition for one
unverified image occurrence of that post before refreshing the next post. The
operation MUST NOT batch-refresh multiple posts before downloading. Selection
MUST be the platform's posts with unverified image occurrences in a
deterministic order, bounded by configured item, byte, and time budgets, and
MUST skip posts whose image occurrences are all already verified without
issuing a refresh request. A per-item failure MUST NOT stop the batch. The
operation's summary SHALL report distinct newly verified works — the count of
distinct MD5 values newly file-verified by this operation across occurrences
— in addition to per-item counts.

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
- **THEN** the summary reports the count of distinct newly file-verified MD5 values (works) alongside occurrence counts, so mirrored or re-encoded copies of one work do not inflate the reported yield
