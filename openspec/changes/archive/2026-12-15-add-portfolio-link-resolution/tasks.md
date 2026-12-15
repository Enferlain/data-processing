# Tasks: add-portfolio-link-resolution

## 1. Rule and wiring

- [x] 1.1 `evaluate_r8` in `media_catalog/resolution/policy.py`: official_link + ≥3 distinct shared md5s (entity-declared ∩ account file-verified) + conflicts gate; `POLICY_VERSION` → `resolution-policy-v5`
- [x] 1.2 Report wiring: rule chain gains R8 after R1/R2; per-rule band `R8 declared link + verified work overlap`
- [x] 1.3 `XMediaPolicy` (`x-media-v1`, bead `62s`): exact-host admission for `pbs.twimg.com`, photo variants only, no Referer; registered for platform `x`

## 2. Tests and validation

- [x] 2.1 R8 confirms the declared-link + 3-verified-shared-works shape (alias and reciprocal absent) with provenance; 2 shared works abstain below threshold
- [x] 2.2 X media policy tests: pbs photo URLs accepted, untrusted hosts/scheme/port/userinfo rejected fail-closed, unknown variant rejected, platform registration pinned
- [x] 2.3 Live dry-run on the standing catalog: R8 evaluates over 474 pending (dormant until verified bytes land; digest `717d94f6fc0adc70`); ruff/ty clean; policy suites green

## 3. Acquisition pass (bead `62s`)

- [x] 3.1 Byte verification over pending targets' unverified x occurrences (42): XMediaPolicy admitted the public pbs CDN, 42/42 downloaded and verified (69 assets with verified md5s)
- [x] 3.2 `--auto` resolution run after verification: R5 evidence 0 — 0 of the 42 verified md5s appear as declared md5s anywhere (liked x posts and booru-mirrored attributed works are different files); R8 dormant (correct); 2 genuine-reciprocal candidates stay pending behind the same-platform competition gate (fail-closed). Activation needs pixiv work ingestion (bead `xux`).

## 4. xux probe: pixiv portfolio ingestion (bead `xux`)

- [x] 4.1 Live probe found and fixed the single-page occurrence bug (`meta_pages: []` vs the captured fixture's `null` — zero media occurrences emitted for live detail fetches); regression-tested with the live shape
- [x] 4.2 Pipeline proven live: listing (60 works) → 12/12 detail fetches → 13/13 byte verifications; 2 of 13 verified originals match catalog-declared md5s on gelbooru/sankaku mirrors (byte-identical mirroring exists)
- [x] 4.3 Honest activation yield 0 — of the 7 R8-eligible pixiv accounts 5 have zero public works, the probe account's works don't overlap its claimed entity's, and the two biggest portfolios sit behind the same-platform competition gate (fail-closed); the real activation population is the operator-bound media-harvest (144,269 candidates)
