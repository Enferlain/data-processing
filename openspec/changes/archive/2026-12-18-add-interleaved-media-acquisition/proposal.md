# Proposal

## Why

Sankaku's signed media tokens die within ~25-40 minutes of issuance regardless of their `e=`/`expires=` parameters (measured live, plan doc §11): batched refresh-then-download fails wholesale (384 dead-link redirects, 61 403s), while interleaved per-item refresh→download verified 494/500 files. That working shape currently exists only as a throwaway pilot script (`tmp/pilot_interleaved.py`); the signed-URL channel (131k unverified image occurrences) has no supported acquisition path.

## What Changes

- New acquisition batch mode: `catalog assets download-fresh` — for one platform's posts whose image occurrences are still unverified, refresh each post's metadata and IMMEDIATELY download+verify one unverified occurrence from that post's fresh signed URLs, item after item.
- Prior-completion skipping: posts whose image occurrences are all already verified are skipped without spending a refresh request, so repeated invocations advance the population (the sweep contract).
- Per-item failure containment: one dead post or dead token never stops the batch; each item's failure is recorded through the standard remote-run and acquisition-run ledgers.
- Batch budgets: item count, total received bytes, and elapsed time, honored across refresh+download together; the batch stops at a budget boundary with durable per-item state.
- The summary reports distinct newly verified works (distinct newly file-verified MD5 values), not only file counts — mirrors hold the same work, so the yield is works, not bytes.
- No new policy, no new provider host admission: refreshes ride the existing metadata adapter contract; downloads ride the existing media request policies, staging, verification, and CAS publication unchanged.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `remote-media-acquisition` — adds the interleaved signed-URL acquisition requirement (per-item refresh-before-download, skip semantics, budgets, and the works-not-files report).
