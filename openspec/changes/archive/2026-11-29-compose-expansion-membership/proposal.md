## Why

Operator review finding 4: four library-expansion composition gaps verified against current code —
attribution entities cannot seed expansion (`plan_library_expansion` rejects `attribution:ID`
seeds outright), numeric e621 artist records stay ineligible even with retained canonical tag
links (`e621_tag_provider_id` fails closed on plain numerics), the confirmed-sibling enumeration
INNER JOINs account candidate tables so accounts membered exclusively through attribution
decisions (NULL account-candidate provenance) drop out, and post-seeded expansion ignores
resolved artist membership. "Everything confirmed to be artist X" must anchor expansion from
every membership side.

## What Changes

- **Entity seeds**: `attribution:ID` seeds plan expansion — the seed resolves as an explicit
  target and its confirmed identity enumerates account and entity siblings under CONFIRMED
  authority.
- **Numeric e621 eligibility**: an e621 entity whose provider id is a plain numeric (an artist
  record, e.g. promoted leads) resolves through its retained tag link — exactly one distinct
  artist-category tag linked to the entity makes it eligible with that tag's identity; none or
  ambiguous stays fail-closed with the reason.
- **Membership siblings, complete**: the account-sibling enumeration covers every account
  member of the seed's identity — account-candidate provenance when present, the confirming
  attribution candidate/decision when the membership came through an attribution decision.
- **Post seeds consume membership**: a post seed's participant accounts contribute their
  confirmed identity's attribution-entity members as CONFIRMED targets where
  capability-supported.

## Capabilities

### artist-library-expansion
- Modified: Target selection retains its authority and provenance (entity seeds, complete
  siblings, post-seed membership)
- Modified: Stable e621 attribution can seed library expansion (numeric records via tag links)
