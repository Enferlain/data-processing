## ADDED requirements

### Requirement: Attribution disagreements resolve work-level endpoints to post evidence

The attribution-disagreements projection SHALL scan retained work-level
relationships and resolve each work endpoint to its member posts, aggregating
post-level attribution evidence across members. Every attribution entry
SHALL carry the member post its evidence came from, so aggregated evidence is
never presented as the endpoint anchor's own. Post-level relationships SHALL
keep their current behavior, and unsupported endpoint kinds SHALL be reported
as exclusions rather than silently dropped.

#### Scenario: materialized work pair reports with preserved provenance

- **WHEN** a confirmed `same_work` relationship joins two works whose member
  posts carry participants and tag-implied attribution on different platforms
- **THEN** the projection reports the pair with each end's aggregated
  attribution, every entry naming its source post, and per-entry platform
  namespaces intact

#### Scenario: post-level relationship unchanged

- **WHEN** a post-level retained relationship exists
- **THEN** the projection reports it exactly as before
