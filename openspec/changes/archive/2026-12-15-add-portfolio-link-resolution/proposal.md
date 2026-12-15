# Proposal: add-portfolio-link-resolution

## Why

The operator's 2026-12-14 directive: "R5 being evidence-only should not mean portfolio overlap can never contribute to automatic resolution. Investigate combinations of verified work overlap with independent attribution evidence as a future acceptance rule." The audit (recorded on bead `data-processing-iuc`, docs/plans/automated-resolution.md §7) quantified the shape: 68 pending candidates carry a provider-declared link but fail R1's alias agreement (renamed handles) and R2's reciprocal (no back-link) — exactly the population a work-overlap rule can reach, provided the account side's hashes are file-verified (x posts declare none).

## What Changes

- **New rule R8 `portfolio_link`** (`resolution-policy-v5`): confirm when the provider-declared link (the same trust anchor R1 rests on) is corroborated by ≥3 distinct shared md5s between the entity's attributed works (provider-declared) and the target account's author-participating posts (account side file-VERIFIED by the acquisition channel). Conflicts gate as everywhere. The declaration carries the identity — a faithful mirror satisfies the overlap exactly as well as the artist, so the work overlap corroborates the declaration rather than replacing it (the same trust shape as R1, byte-level corroboration instead of lexical).
- **R5 unchanged**: portfolio overlap remains evidence-only standalone; R8 is the combination that consumes it.
- **`x` media request policy** (`x-media-v1`, bead `data-processing-62s`): the acquisition channel gains the bounded request policy for the public `pbs.twimg.com` photo CDN, so byte verification can run over x occurrences at all (previously `policy_failure` at planning: no platform policy existed). Host admission is exact-host, photo hosts only; video hosts join after a live capture shows them.

## Impact

- Affected specs: `automated-identity-resolution` (acceptance-combination requirement gains the portfolio-link rule).
- Code: `media_catalog/resolution/policy.py` (R8, POLICY_VERSION v5), `media_catalog/resolution/report.py` (rule chain + band), `media_catalog/acquisition/policies.py` (`XMediaPolicy`).
- Regression anchors: R8 confirms a declared-link candidate whose alias agreement and reciprocal are absent but with 3 verified shared works; 2 shared works abstain (threshold); R8 dormant where no verified bytes exist.
