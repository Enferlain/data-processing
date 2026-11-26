## ADDED requirements

### Requirement: Artist lead matched URLs are plausible profiles

Lead recording SHALL validate that x/twitter matched URLs are
handle-shaped — a single path segment that is not a reserved intent path,
within bounded length and handle character set — and SHALL report rejected
implausible URLs as an exclusion rather than recording them as leads.

#### Scenario: intent page URL rejected

- **WHEN** an index hit's matched URL is `https://x.com/i`

- **THEN** no lead is recorded for that URL and the rejection is reported as
  an exclusion

#### Scenario: valid handle URL recorded

- **WHEN** the matched URL is `https://x.com/Some_Handle`

- **THEN** the lead records it as before
