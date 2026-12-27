# Spec Delta

## ADDED Requirements

### Requirement: Sankaku md5-window refresh renders a bounded multi-MD5 tag query
The adapter SHALL render a post-window refresh as one keyset listing whose tag query is `md5:` followed by the window's MD5 values, comma-separated: one to twelve values, each normalized to 32 lowercase hexadecimal characters, deduplicated and ordered so a window always renders the same request. The rendered target SHALL NOT exceed 500 characters and request identities SHALL carry no credential, token, or signed-URL material; the response normalizes through the captured keyset post contract.

#### Scenario: A multi-MD5 window hits
- **WHEN** a window of ten MD5s is rendered and the provider returns the matching posts
- **THEN** one request carries the comma-separated `md5:` tag query on the keyset post-listing path with the instance page size, and every returned post normalizes to its facts and media occurrence under the captured post contract

#### Scenario: Partial response is not an error
- **WHEN** the provider returns only some of the requested posts
- **THEN** the returned posts normalize normally and the absent ones raise no outcome

#### Scenario: The declared maximum window is twelve
- **WHEN** a caller asks the adapter for its maximum window
- **THEN** it answers twelve, and a caller requesting a larger window is refused before any run is opened

#### Scenario: Bounds are enforced before any request
- **WHEN** a window carries more than twelve values, a value that is not 32 hexadecimal characters, no value at all, or a rendered target longer than 500 characters
- **THEN** the adapter refuses before any request is made or any run is opened

#### Scenario: The same window renders the same request
- **WHEN** the same MD5 values reach the renderer in a different order or with a duplicate
- **THEN** the rendered target and the request identity are identical to the canonical rendering

#### Scenario: Deleted status keeps its meaning
- **WHEN** a returned post carries the provider's deleted status
- **THEN** the post lands with deleted availability exactly as a single-post refresh records it, and the adapter leaves its media occurrence unchanged, as today

#### Scenario: Request identity is token-free
- **WHEN** a window request is rendered
- **THEN** its request identity and request target consist only of the `md5:` query text and the cursor position — no bearer token, login, or signed media parameter appears

#### Scenario: The response contract is capture-pinned
- **WHEN** the window refresh surface ships
- **THEN** a captured, redacted fixture of an actual multi-MD5 keyset response pins the parsed shape alongside the existing keyset fixtures
