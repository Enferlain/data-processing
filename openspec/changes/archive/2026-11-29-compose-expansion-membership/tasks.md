## 1. Entity seeds (finding 4a)

- [x] 1.1 `plan_library_expansion` accepts `attribution:ID`; `_seed_revision` attribution
      branch; `_candidate_choices` attribution branch (seed EXPLICIT + identity siblings:
      accounts and entities, CONFIRMED with provenance)
- [x] 1.2 Tests: entity seed plans its own target; seed with confirmed identity enumerates
      account + entity siblings; capability-less seed surfaces as exclusion

## 2. Numeric e621 eligibility (finding 4b)

- [x] 2.1 `_e621_attribution_target`: plain-numeric provider ids resolve through the retained
      tag link (exactly-one artist-category tag; zero/ambiguous fail closed with reasons);
      revision covers the link set
- [x] 2.2 Tests: numeric entity with one tag link is executable with that tag; no link fails
      closed; two distinct linked tags fail closed ambiguous; `tag:<ID>` unchanged

## 3. Membership siblings complete (finding 4c)

- [x] 3.1 Account-sibling query enumerates all identity account members with LEFT-JOIN
      provenance and attribution fallback; reference cites the actual confirming
      candidate/decision
- [x] 3.2 Tests: account membered exclusively through an attribution decision (NULL account
      provenance) enumerates citing the attribution candidate; account-candidate members
      unchanged; entity-pair-confirmed siblings enumerate from entity seeds

## 4. Post seeds consume membership (finding 4d)

- [x] 4.1 Post branch enumerates participant accounts' confirmed identity's attribution-entity
      members as CONFIRMED targets
- [x] 4.2 Test: post with a participant whose identity holds an e621 entity surfaces that
      entity as a confirmed choice; capability-less entities excluded with reasons

## 5. Verification and close

- [x] 5.1 Full gates: pytest, ruff, format, ty
- [x] 5.2 Live: plan expansion from the yaa-promoted numeric entities (24584 has a tag link;
      115103/119074 have none — expect executable vs fail-closed); plan from an x account
      seed (no confirmed identities live — zero siblings, honest)
- [x] 5.3 Archive, sync specs, CHANGELOG, close bead 9gm, commit
