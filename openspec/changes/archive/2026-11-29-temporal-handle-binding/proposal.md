## Why

Operator review of the onu/nw9 work found two gaps in the temporal handle-resolution domain:
the `handle-resolution` report's candidate query matches snapshot handles without scoping
candidate accounts to the reference's platform (a namespace leak), and its corroboration is a
flat "corroborated" that cannot distinguish temporal ownership from historical agreement or
ambiguous handle reuse. Separately, no operation connects a handle claim to a stable account:
the report is read-only and confirmation rejects handle references — the q71 legacy-likes
import would produce evidence but no supported workflow without manual SQL.

## What Changes

- **Report correctness**: candidates are scoped to the reference's platform; corroboration
  distinguishes `temporal` (the claim was observed while/after the account held the handle),
  `historical` (the account acquired the handle only after the claim — reuse risk, or claim
  time unknown), and rows carry an `ambiguous` flag when multiple candidate accounts show the
  handle, plus the claim's own observation time.
- **Reviewed binding**: an operator-gated, evidence-backed binding connects a handle reference
  to a specific stable account — the account's snapshot history must show the claimed handle on
  the reference's platform (fail-closed otherwise), the decision is recorded append-only with
  the temporal evidence (handle first/last observed, claim observed), the reference resolves,
  and pending attribution candidates retarget, enabling the normal confirmation path. Release
  reverses the live state (reference un-resolves, pending candidates un-retarget) retaining the
  ledger; confirmed candidates keep their own decisions.

## Capabilities

### link-resolution
- Modified: Handle references report temporal account evidence (platform scoping, temporal
  levels, ambiguity)
- Added: Handle references bind to accounts through reviewed decisions
