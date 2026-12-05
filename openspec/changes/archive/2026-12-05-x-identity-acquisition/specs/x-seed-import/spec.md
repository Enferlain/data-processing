## ADDED requirements

### Requirement: FxTwitter re-enrichment binds current handles by stable id

The system SHALL provide an operator-gated FxTwitter re-enrichment pass over
existing X posts: for each author account lacking handle observations, one
bounded `/2/status` fetch of the account's own post, with the live author's
stable account id VERIFIED against the account before anything is retained.
A verified fetch SHALL record the full response as a raw observation and
write the current profile as an ordinary today-observed account snapshot
through the existing snapshot contract; a stable-id mismatch SHALL retain
nothing against the account. Post tombstones SHALL fall back to the
account's next post within a bounded per-author attempt cap and SHALL never
touch account availability. Re-observation of an unchanged profile SHALL be
a no-op; a changed handle SHALL add exactly one new snapshot state. Every
fetch SHALL record its remote run, request, and raw through the remote-sync
ledger under an explicit enrichment origin, and a request budget SHALL stop
the pass while the planned population is fully counted.

#### Scenario: A current handle lands on its stable account

- **WHEN** the pass fetches a retained post whose live author's stable id
  equals the account's native id
- **THEN** the account gains a today-observed snapshot carrying the current
  handle, and the fetch is fully recorded in the run, request, and raw
  ledgers

#### Scenario: A live author that is not the account writes nothing

- **WHEN** the fetched post's live author carries a different stable id than
  the account the participant row names
- **THEN** no snapshot is written against the account, and the anomalous
  response is retained as the evidence of the mismatch

#### Scenario: Tombstones fall back and never mark availability

- **WHEN** an author's most recent post is deleted but an older post is live
- **THEN** the pass retries within its attempt cap, and a fully tombstoned
  author leaves the account's availability untouched and stays eligible for
  the next explicit run

#### Scenario: Current ownership never claims historical ownership

- **WHEN** the pass writes today's handle for an account
- **THEN** the write is a snapshot bound by stable id, never by handle —
  no platform reference is bound, no claim is reclassified, and a claim
  predating the first observation stays historical in the
  handle-resolution report

### Requirement: Artist handle claims resolve through profiles without binding

The system SHALL provide an operator-gated pass resolving the retained
artist-URL handle claims through `/2/profile/{handle}`: route paths SHALL
never reach the network, claims SHALL dedupe case-insensitively, and a 404
SHALL keep the claim unilateral without touching the claimed account's
availability. A resolved profile SHALL materialize the claimed account by
its stable id with a today-observed snapshot and SHALL extract the
profile's reciprocal links — its website and its description URL facets —
as cross-platform discovery evidence naming the claiming entities. No
resolution SHALL bind a platform reference, confirm a candidate, or
otherwise decide identity: binding stays a reviewed handle-bind decision.

#### Scenario: A resolvable claim materializes its account and links

- **WHEN** a retained artist URL claims a handle whose live profile carries
  a stable id and a website
- **THEN** the account materializes under its stable id with a today
  snapshot, the reciprocal links report names the claiming entities, and no
  platform reference is bound

#### Scenario: A renamed or deleted account keeps its claim unilateral

- **WHEN** a claimed handle returns user-not-found
- **THEN** the claim stays unilateral, nothing materializes, and the
  account's absence today is recorded as an honest tombstone — the account
  may exist under a new name

#### Scenario: Unchanged re-observation is a no-op

- **WHEN** the pass re-fetches a profile whose state matches the retained
  snapshot
- **THEN** the fetch is fully ledgered while no duplicate profile state is
  written; a changed handle adds exactly one new snapshot state
