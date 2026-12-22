# labeling

Human review surfaces: the pair-label candidate queue with autoconfirm calibration, the
localhost artist identity review UI, remote-media display for review, and operator-invented
labels.

## What belongs here / what does not

- Belongs: queue building and calibration, the review server/UI and its session state,
  label CRUD and assertions.
- Does not: candidate generation (`discovery/`), automated rule decisions
  (`resolution/`), the review-queue *projection* shown to operators
  (`projections/review_queue.py` — labeling consumes it), media storage (`storage/`).

## Module organization

- `queue.py` — `CandidateQueue`/`build_queue`: pair candidates with the calibrated
  scoring feed; `autoconfirm_identical_md5_pairs` (the one autoconfirm: byte-identical
  assets, 59/59 operator calibration, zero exceptions).
- `calibration.py` — Wilson-interval calibration math; a pure-math leaf consumed by
  root `scoring.py` (do not move it without moving that edge too).
- `identity_review.py`, `server.py`, `render.py`, `state.py` — the artist identity
  review mode: localhost server routes, session navigation, rendered pages, decision
  path through the existing review contracts.
- `media.py`, `remote.py`, `sankaku.py` — bounded display-media resolution for review,
  the remote-media route, sankaku lookup for review-side probing.
- `operator_labels.py` — operator-invented label CRUD, append-only assertions, and
  current-state/byte-identical-content expansion search (moved from the package root
  2026-12-22).

## Contracts

- Every decision through the server or queue records its author; nothing in labeling
  confirms silently.
- Credentials are never rendered; private paths are redacted in every served shape.

## Dependencies

`acquisition` (display-media policy), `adapters`, `projections`, `discovery`
(lazy in server routes — placement is load-bearing).

## Associated tests

`tests/test_labeling.py`, `test_labeling_audit.py`, `test_labeling_remote.py`,
`test_identity_review.py`, `test_operator_labels.py`, `test_pool_membership.py`.
