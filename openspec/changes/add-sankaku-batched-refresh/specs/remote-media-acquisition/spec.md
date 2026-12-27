# Spec Delta

## MODIFIED Requirements

### Requirement: Signed-URL channels interleave refresh and download per item
The system SHALL provide an explicit batch acquisition operation that, for one selected platform, interleaves metadata refresh and media download at item granularity: for each selected post with an unverified image occurrence, the operation refreshes that post's metadata through the platform's metadata adapter and, when the refresh completes, immediately plans and executes acquisition for one unverified image occurrence of that post before refreshing the next post. The operation MUST NOT batch-refresh beyond a window of 12 posts. Selection SHALL be the platform's posts with unverified image occurrences in the order defined by the harvest-selection requirement, bounded by configured item, byte, and time budgets, and SHALL skip posts whose image occurrences are all already verified without issuing a refresh request. A per-item failure MUST NOT stop the batch. The operation's summary SHALL report both distinct newly file-verified MD5 values AND distinct work components that gained their first file-verified occurrence through this operation, as separate counts.

#### Scenario: Each download rides its own fresh URL
- **WHEN** the operation processes a post whose signed URLs were refreshed
- **THEN** the occurrence's download is planned from the refreshed metadata before any post outside its window is refreshed, so the transfer happens inside the same token window as its refresh

#### Scenario: Already-verified posts are skipped without refresh spend
- **WHEN** a post's image occurrences are all linked to verified assets
- **THEN** the operation skips the post without issuing a metadata refresh or media request, and repeated invocations advance to unprocessed posts

#### Scenario: One dead item never stops the batch
- **WHEN** one post's refresh fails or its download exhausts its per-item attempts
- **THEN** the operation records that item's failure through the standard run ledgers and continues with the next post

#### Scenario: Budget boundary stops the batch durably
- **WHEN** the configured item, byte, or time budget is reached between items or between windows
- **THEN** the operation stops starting new items, no window is opened that would exceed the item budget, and completed items remain verified and inspectable through the standard acquisition run records

#### Scenario: The summary reports works, not only files
- **WHEN** the batch completes with occurrences verified
- **THEN** the summary reports downloaded occurrence counts, the count of distinct MD5 values newly file-verified by this operation, and the count of distinct work components that gained their first file-verified occurrence through this operation, as separate numbers — mirrored or re-encoded copies of an already-verified work inflate the file and hash counts but never the work-component count

#### Scenario: Window refresh stays inside the token lifetime
- **WHEN** windowed refresh runs at the default window of 10 posts and every download uses its full 90-second per-item time budget
- **THEN** every transfer of the window is requested no later than 15 minutes plus the local verification and publication time of the preceding items after the window's refresh, no window holds more than 12 posts (18 minutes on the same basis), and both stay inside the earliest measured token expiry of 25 minutes

#### Scenario: Platforms without MD5 windowing keep per-item interleave
- **WHEN** the selected platform cannot address posts by declared MD5 in one request, or windowed refresh is switched off
- **THEN** the operation refreshes at most one post before that post's download and never batches several posts into one refresh

#### Scenario: A failed window falls back to per-post refresh
- **WHEN** a window's refresh fails before any post of the window is refreshed, for a reason other than credentials, authorization, or a provider rate limit
- **THEN** each post of the window is refreshed through the per-item path in the same run and its outcome is recorded per item, so one failed window never blocks the harvest

## ADDED Requirements

### Requirement: Locally present occurrences are skipped without network spend
The interleaved operation SHALL skip, without any metadata or media request, an unverified occurrence whose latest local pickup sighting for any of its pickup locators has status `present`, and SHALL report the number of skipped occurrences. A skipped occurrence stays unverified — a pickup sighting is not file verification — and becomes selectable again when no pickup locator of the occurrence has a latest sighting of `present`.

#### Scenario: A present pickup sighting skips refresh and download
- **WHEN** an occurrence's most recent local pickup sighting for a locator reports `present`
- **THEN** the operation issues no refresh and no media request for it, counts it as locally present skipped, and leaves it unlinked to any asset

#### Scenario: A later missing sighting re-enables the occurrence
- **WHEN** a later local pickup sighting for that locator reports `missing` and no other locator of the occurrence is present
- **THEN** the occurrence is selectable again and is refreshed and downloaded by the next run

### Requirement: Window refreshes are ledgered once per window
A windowed refresh SHALL be recorded as exactly one remote run for the whole window — never one run per post — carrying the window's request identity and raw observation; every refreshed post and occurrence SHALL link to that run through its revision observations. Per-post fallback refreshes SHALL be recorded as ordinary per-post runs and counted. The summary SHALL list each window's remote run with the counts of posts requested, refreshed, downloaded, failed, not returned, and deleted.

#### Scenario: One run records ten refreshed posts
- **WHEN** a window refreshes ten posts and their downloads run
- **THEN** exactly one remote run and its raw observations exist for the window, each refreshed occurrence's revision observations point at that run, and the ten downloads are recorded as ordinary acquisition runs

#### Scenario: The window's run identity stays bounded and secret-free
- **WHEN** a window run is opened
- **THEN** its target and request identity consist only of the `md5:` query text and the cursor position, fit the run ledger's length limits, and contain no credential, token, or signed-URL material

### Requirement: Posts a window does not return are not downloaded
When a window's response omits a requested post, the operation SHALL retry that post alone through the single-post refresh in the same run. A post that no refresh returns, or that a refresh returns with the provider's deleted status, SHALL NOT be downloaded from its retained URL; the operation SHALL count it and record a `missing` or `deleted` refresh sighting on its occurrence, which stays out of selection for the terminal-failure cooldown until a later refresh returns it.

#### Scenario: Partial hit
- **WHEN** a window requests ten MD5s and the response carries eight of the posts
- **THEN** the eight are downloaded in order, each of the other two is retried alone through a single-post refresh, and the window is still one remote run

#### Scenario: A changed MD5 is recovered by the single-post refresh
- **WHEN** the single-post refresh returns a post the window missed
- **THEN** its download proceeds in the same run and its current declared MD5 is retained for later windows

#### Scenario: Nothing returns the post
- **WHEN** the single-post refresh also returns nothing
- **THEN** the post is counted as not returned with a `missing` refresh sighting and no download

#### Scenario: Deleted post
- **WHEN** a refresh returns the post with the provider's deleted status
- **THEN** its facts land as observed, its occurrence receives a `deleted` refresh sighting recorded after the one the refresh itself writes, no download is attempted, and the post is counted as deleted

#### Scenario: Recovery after the cooldown
- **WHEN** a later refresh returns a previously not-returned post
- **THEN** the new `available` sighting makes the occurrence selectable again
