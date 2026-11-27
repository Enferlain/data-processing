## ADDED requirements

### Requirement: Account seeds probe artist identifiers from recovered profile URLs
Account-seeded discovery SHALL plan and execute `artist_identifier` index
probes from the seed account's own profile material: its canonical URL, the
profile URLs its snapshot history provides, and one profile URL per distinct
historical handle observed for the account (X accounts only, most recent
first, deduplicated). The planner and the executor SHALL derive the same
probe values from the same account material, and an account seed without
profile material SHALL exclude the method naming the missing material. This
material is independent of the operator search term, which SHALL remain the
only source for weak artist name strategies.

#### Scenario: Account seed with recovered handles probes the index

- **WHEN** an X account seed's snapshots carry its current handle and an
  earlier renamed handle
- **THEN** the planner plans `artist_identifier` steps probing a profile URL
  for each distinct handle, current first, without requiring a search term

#### Scenario: Executor resolves the planned probe values

- **WHEN** an account-seeded `artist_identifier` step executes
- **THEN** the step's query values are the account's profile URLs, matching
  the planner's planned evidence

#### Scenario: Account without profile material excludes the method

- **WHEN** an account seed has no canonical URL, no snapshot profile URL, and
  no observed handle
- **THEN** the `artist_identifier` method is excluded naming the missing
  material, and weak artist strategies are unaffected

#### Scenario: Search term strategies unchanged

- **WHEN** an account seed runs with an operator search term
- **THEN** artist name strategies use the term as before and identifier
  probes use only the account's profile material
