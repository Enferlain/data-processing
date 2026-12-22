#!/usr/bin/env bash
# Audit workflow trace: offline CLI demonstration on a throwaway fixture.
# Never touches catalog-output/ or the live catalog. Network commands are
# run only in their offline modes (--resolve-only, discover without --live,
# download-plan) to prove wiring without provider calls.
set -u
cd /home/imi/Projects/data-processing
FIX=/tmp/audit-fixture
CAT="$FIX/cat.sqlite3"
run() {
  echo; echo "### $*"
  out=$(timeout 120 uv run catalog "$@" 2>&1); code=$?
  echo "$out" | head -40
  [ -n "$out" ] && [ "$(echo "$out" | wc -l)" -gt 40 ] && echo "  ... (truncated)"
  echo "### exit=$code"
}

echo "=========== W6: existing collection/archive ==========="
run init "$CAT"

cat > "$FIX/bookmarks.json" <<'EOF'
{
  "export_metadata": {"exported_at": "2026-08-05T00:00:00Z"},
  "folders": {},
  "bookmarks": [
    {
      "tweet_id": "42",
      "full_text": "ocean light — see https://danbooru.donmai.us/posts/77665544",
      "created_at": "Wed Aug 05 00:00:00 +0000 2026",
      "status": "available",
      "folders": ["art"],
      "author": {
        "user_id": "7",
        "screen_name": "user_7",
        "name": "User 7",
        "description": "watercolor artist on https://www.pixiv.net/users/1234",
        "url": "https://artist.example",
        "location": "Somewhere"
      },
      "media": [
        {"type": "photo", "url": "https://example.test/b.jpg"}
      ],
      "unknown_future_field": {"retained": true}
    }
  ]
}
EOF

run ingest xarchive --catalog "$CAT" "$FIX/bookmarks.json" --json
echo "--- re-import (idempotency) ---"
run ingest xarchive --catalog "$CAT" "$FIX/bookmarks.json" --json
run stats "$CAT"
run search "$CAT" "ocean" 2>/dev/null || run search "$CAT" --help
run media list --catalog "$CAT" 2>/dev/null || run media --help

echo "=========== W1: post URL entry (offline resolution) ==========="
run fetch "$CAT" "https://danbooru.donmai.us/posts/77665544" --resolve-only
run fetch "$CAT" "https://gelbooru.com/index.php?page=post&s=view&id=998877" --resolve-only
run fetch "$CAT" "https://x.com/user_7/status/42" --resolve-only

echo "=========== unified discovery session (offline plan) ==========="
run discover "$CAT" --url "https://danbooru.donmai.us/posts/77665544"
run discover "$CAT" --post 2
run discover "$CAT" --account 1

echo "=========== W4/W5: file + hash entry ==========="
uv run python - <<'EOF'
from PIL import Image
Image.new("RGB", (8, 8), "cornflowerblue").save("/tmp/audit-fixture/seed.png")
EOF
run seed create "$CAT" --url "https://example.test/b.jpg" --declared-md5 761b6db8bcdca7e6f7993840159ed2fa --file "$FIX/seed.png" --note "audit fixture seed" --json
run discover "$CAT" --file "$FIX/seed.png"

echo "=========== link discovery + candidate passes (offline) ==========="
run discover-links "$CAT"
run lexical "$CAT"
run links "$CAT" --json
run matches "$CAT" --json
run leads "$CAT" --json 2>/dev/null || run leads --help

echo "=========== review surfaces ==========="
run match-show "$CAT" "post:1" --json 2>/dev/null || run matches "$CAT" --json
run review --help 2>/dev/null || true

echo "=========== provenance inspection ==========="
run as-of "$CAT" --help 2>/dev/null | head -12
run timeline "$CAT" --help 2>/dev/null | head -12 || run as-of --help 2>/dev/null | head -12

echo "=========== acquisition planning (offline) ==========="
run assets download-plan --help 2>/dev/null | head -16 || run assets --help 2>/dev/null | head -20

echo "=========== exports ==========="
run export plan "$CAT" --help 2>/dev/null | head -14 || run export --help 2>/dev/null | head -14

echo "=========== corpus report (offline derivation) ==========="
run corpus report "$CAT" 2>/dev/null || run corpus --help

echo "=========== backup/restore round-trip ==========="
run backup --help 2>/dev/null | head -12

echo "=========== health ==========="
run schema "$CAT" --json 2>/dev/null | head -12
run doctor "$CAT" 2>/dev/null | head -12 || run adapter-doctor 2>&1 | head -12

echo "=========== WORKFLOW TRACE DONE ==========="
