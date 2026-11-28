## ADDED requirements

### Requirement: Artist lead promotion fetches retained entities with provenance
The system SHALL provide an operator-gated, request-budgeted promotion of recorded artist
leads into retained attribution entities: each promotion executes one bounded
artist-record fetch for the lead's provider and artist native id, persisting the entity with
its URLs, names, and tag links through the normal attribution persistence path. Each
promotion SHALL be traceable end to end — the lead (with its session and index snapshot
revision), the promotion's remote run (requests, adapter identity, budgets), and the
resulting attribution entity — through an explicit association recording the promotion
outcome. Promotion SHALL be idempotent: one promotion per lead, and a lead whose provider
and artist id already promoted skips with the prior promotion named, while failed
promotions remain retryable. The command SHALL stop at a lead boundary when its request
budget is exhausted and report promoted, skipped, and failed counts with per-lead reasons.
Promotion SHALL NOT be planned by discovery: it is an operator-invoked follow-up, and
promoted entities SHALL remain ordinary attribution entities usable by every later stage.

#### Scenario: an operator promotes a lead

- **WHEN** the operator promotes a recorded artist lead and the provider's artist fetch
  succeeds
- **THEN** a retained attribution entity exists for the artist with its URLs, names, and
  provider tag link, and the promotion association names the lead, the remote run, and the
  entity

#### Scenario: the duplicate pair skips

- **WHEN** two leads name the same provider artist id and the first promotes successfully
- **THEN** the second lead skips with the prior promotion named and no second fetch runs

#### Scenario: a failed promotion retries

- **WHEN** a promotion's fetch fails and the operator re-invokes the command
- **THEN** the failed lead is attempted again

#### Scenario: the request budget stops at a lead boundary

- **WHEN** the command's request budget cannot fit another artist fetch
- **THEN** the command stops before starting the next lead and names the boundary

#### Scenario: a promoted entity feeds the link pass

- **WHEN** an artist entity is promoted with its URLs and the link pass runs
- **THEN** the entity's URLs surface as attribution-subject link observations like any
  retained entity's

#### Scenario: promotion is never discovery-planned

- **WHEN** discovery records artist leads from identifier index steps
- **THEN** it plans no promotion follow-up; only an operator invocation promotes
