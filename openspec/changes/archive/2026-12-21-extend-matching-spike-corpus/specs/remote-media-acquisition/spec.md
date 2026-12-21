# Spec Delta

## ADDED Requirements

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
