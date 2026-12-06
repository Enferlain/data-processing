# artist-identity-review-ui Specification

## Purpose

An artist identity review mode of the existing localhost application:
operator-driven confirm/reject/defer over the shared review queue, with
side-by-side profiles, representative artworks, identity membership, and
dossier access — kept strictly separate from work-identity pair labeling and
delegating every decision to the existing candidate review contracts.

## Requirements

### Requirement: Artist-grouped candidate navigation

The review interface SHALL present the shared review queue's propositions
grouped by artist, in the queue's ordering, and SHALL support navigating
between propositions and between artist groups with a visible position
indicator and the group's proposition count.

#### Scenario: Navigation moves through the artist-grouped queue

- **WHEN** the operator advances past the last proposition of one artist group
- **THEN** the interface presents the next artist group's first proposition
  with an updated position indicator

### Requirement: Side-by-side profiles and account metadata

Each proposition view SHALL present the subject artist's provider profile —
primary name, aliases, and platform — beside the target's presentation: for an
account target, the account's current handle, display name, bio, website, and
platform; for a handle-reference target, the claimed handle and its temporal
corroboration; for an entity target, that entity's profile.

#### Scenario: Entity profile beside account metadata

- **WHEN** a proposition relates a danbooru artist entity to a resolved X
  account
- **THEN** the view shows the entity's primary name and aliases on one side
  and the account's handle, display name, bio, and website on the other

### Requirement: Representative shared artworks

Each proposition view SHALL present a bounded set of representative artworks
for the subject and the target, resolved through the same media
infrastructure the pair-labeling interface uses (managed local storage or
bounded remote media), without enqueuing or labeling any pair.

#### Scenario: Artwork previews resolve without pair labeling

- **WHEN** a proposition view renders representative artworks for the subject
  artist
- **THEN** the artworks display through the shared media resolution paths and
  no pair candidate or pair label is created or modified

### Requirement: Confirmed identity membership is displayed

The view SHALL display the confirmed identity membership of the subject and
the target when present, so a decision can be made in the context of
existing identities.

#### Scenario: Existing membership shown on the proposition

- **WHEN** the subject entity already belongs to a confirmed identity
- **THEN** the view names that identity with the subject's profile

### Requirement: Evidence provenance, temporal uncertainty, and conflicts

The view SHALL present each proposition's evidence with provenance —
evidence kind, claim source, and observation time — together with the queue's
temporal-uncertainty and conflict flags, so the operator sees what supports
the proposition, what restates it, and what warns against it.

#### Scenario: Reuse-risk flag appears with the claim evidence

- **WHEN** a proposition carries a handle temporal-uncertainty flag
- **THEN** the view displays that flag alongside the claiming evidence and
  its observation time

### Requirement: Decisions go through the existing review contracts

Confirm, reject, and defer SHALL be recorded by the existing candidate review
service — the same ledger, optimistic concurrency, conflict fail-closed
behavior, and identity-membership semantics as CLI candidate review. The
interface SHALL submit decision intents to the server and SHALL NOT implement
review logic itself. A decision submitted against a candidate that changed
concurrently SHALL fail with the concurrency error surfaced to the operator,
and nothing SHALL be recorded for that attempt.

#### Scenario: Browser decision lands in the shared ledger

- **WHEN** the operator confirms a proposition through the review interface
- **THEN** the decision is recorded in the candidate decision ledger with
  identity membership applied exactly as the CLI review path applies it, and
  the proposition leaves the pending queue

#### Scenario: Stale decision is rejected, not overwritten

- **WHEN** evidence was added to a candidate after the interface loaded it
  and the operator submits a decision
- **THEN** the server rejects the decision with the concurrency error and
  the interface shows it, leaving the candidate's review state unchanged

### Requirement: Artist dossier access

The review interface SHALL expose the composed artist dossier for the
proposition's subject artist from within the proposition view.

#### Scenario: Dossier is reachable per proposition

- **WHEN** the operator opens a proposition's dossier view
- **THEN** the composed dossier for the subject artist is presented,
  including its identity, presence, and work sections

### Requirement: Keyboard shortcuts for navigation and decisions

The interface SHALL provide keyboard shortcuts for proposition navigation
(next, previous) and for the decision actions (confirm, reject, defer), and
SHALL document the bindings on the page.

#### Scenario: Decision by keyboard

- **WHEN** the operator presses the confirm shortcut on a loaded proposition
- **THEN** the confirm decision is submitted and, on success, the next
  proposition in the queue ordering is presented

### Requirement: Pair labeling stays separate

The identity review mode SHALL operate on its own queue, routes, and state,
and SHALL NOT present, enqueue, or modify work-identity pair candidates or
pair labels; the pair-labeling interface's behavior SHALL be unchanged by the
presence of the identity review mode.

#### Scenario: Pair labeling unaffected

- **WHEN** the identity review mode is used against a catalog that also has
  a pair-labeling queue
- **THEN** pair candidates, pair labels, and the pair-labeling queue remain
  exactly as they were
