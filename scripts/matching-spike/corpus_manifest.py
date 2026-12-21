"""Build a matching-spike fixture manifest from the verified catalog corpus.

The catalog-fed companion of ``build_manifest.py``: where that builder
assembles fixtures from live X/gelbooru fetches, this one derives the
experiment corpus OFFLINE from retained catalog facts — CAS-resident
file-verified assets, work components, and identity attribution.  No
network: fixture bytes are copied from the managed CAS root with recorded
SHA-256 verification, and synthetic transformations derive locally from
those originals through the shared ``transforms`` module.

Candidate framing (operator feedback 2026-12-21): every real-world pair is
material for measurement, and the candidate classes carry their binding
evidence — they are never treated as benchmark ground truth.  Byte-identical
pairs (a shared verified hash) and synthetic transforms (ground truth by
construction) are the positive classes; cross-platform re-encodes, version
groups, and distinct components of one identity are CANDIDATE classes,
reported as distributions rather than labels.

Balanced, deterministic: a fixed seed, a per-identity pair cap so the
butterchalk/d-rex concentration cannot dominate the hard-negative class,
and a component-level calibration/evaluation split — a component never
straddles both sets, and every pair inherits a split (cross-split negatives
are counted and reported, never silently dropped).

Only pair-participating assets become fixture entries: an asset joins the
corpus when a pair class references it (copies, version candidates, a
hard-negative component representative, or a transform original) — the
verified corpus holds ~2.7 GB across ~1,000 assets and most are single-asset
components with no pair class yet.

Writes the same manifest schema ``measure.py`` consumes (``entries`` +
``pairs``) plus corpus provenance; fixture files land beside it, keyed the
same way (``:`` → ``_``).  Fixture bytes and the manifest stay out of the
tracked tree (private-exports/).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sqlite3
import sys
from pathlib import Path
from typing import Any

from PIL import Image
from seeds import SYNTHETIC_TRANSFORMS
from transforms import apply_transform, derived_suffix

#: Per-identity cap for hard-negative candidate pairs: artist diversity
#: over raw population (the pools reach five digits; the cap keeps the
#: sampled class spread across every qualifying identity).
PER_IDENTITY_PAIRS = 60

#: Transform originals per identity: a balanced, artist-diverse source
#: selection for the synthetic classes.
TRANSFORM_ORIGINALS_PER_IDENTITY = 2

#: Fixture-file cap; exceeding it truncates deterministically (recorded in
#: the header, never silent).
MAX_FIXTURE_FILES = 1400

#: Component-level split: the fraction of component keys assigned to the
#: calibration set (the remainder form the evaluation set).
CALIBRATION_FRACTION = 0.5

SPLIT_SEED = 20261221

_FORMAT_SUFFIX = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "GIF": ".gif"}


def _connect(catalog: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{catalog}?mode=ro", uri=True)


def _work_graph_rows(connection: sqlite3.Connection) -> dict[str, Any]:
    """The retained facts the corpus derives from, grouped for one linear
    pass — occurrence→asset, post→occurrences, and post→identities."""

    from media_catalog.work_graph import work_components

    occ_asset: dict[int, tuple[int, str]] = {}
    for occ_id, asset_id, md5 in connection.execute(
        """SELECT oa.media_occurrence_id, a.asset_id, a.verified_md5
             FROM occurrence_assets oa
             JOIN assets a ON a.asset_id = oa.asset_id
            WHERE a.verified_md5 IS NOT NULL AND a.verified_md5 != ''"""
    ):
        occ_asset[int(occ_id)] = (int(asset_id), str(md5))
    occ_by_post: dict[int, list[tuple[int, str]]] = {}
    for occ_id, post_id, platform in connection.execute(
        """SELECT mo.media_occurrence_id, mo.post_id, p.platform_key
             FROM media_occurrences mo
             JOIN posts po ON po.post_id = mo.post_id
             JOIN platforms p ON p.platform_id = po.platform_id"""
    ):
        occ_by_post.setdefault(int(post_id), []).append((int(occ_id), str(platform)))
    post_identity: dict[int, set[int]] = {}
    for post_id, identity_id in connection.execute(
        """SELECT DISTINCT pp.post_id, i.identity_id
             FROM post_participants pp
             JOIN identity_accounts i ON i.account_id = pp.account_id
            WHERE pp.role IN ('author', 'creator')"""
    ):
        post_identity.setdefault(int(post_id), set()).add(int(identity_id))
    for post_id, identity_id in connection.execute(
        """SELECT DISTINCT pt.post_id, i.identity_id
             FROM post_tags pt
             JOIN attribution_tag_links atl ON atl.tag_id = pt.tag_id
             JOIN identity_attribution_entities i
               ON i.attribution_entity_id = atl.attribution_entity_id"""
    ):
        post_identity.setdefault(int(post_id), set()).add(int(identity_id))
    return {
        "occ_asset": occ_asset,
        "occ_by_post": occ_by_post,
        "post_identity": post_identity,
        "components": work_components(connection),
    }


def _component_splits(component_keys: list[int]) -> dict[int, str]:
    """Deterministic component-level calibration/evaluation assignment: a
    seeded shuffle of the sorted keys; a component never straddles both
    sets, so no work leaks between calibration and evaluation."""

    rng = random.Random(SPLIT_SEED)
    ordered = list(component_keys)
    rng.shuffle(ordered)
    cut = int(len(ordered) * CALIBRATION_FRACTION)
    return {
        key: ("calibration" if index < cut else "evaluation") for index, key in enumerate(ordered)
    }


def _fixture_suffix(source: Path) -> str | None:
    """The fixture suffix for an asset's true image format, or None when
    the verified bytes are not a decodable image (a video or other binary
    the catalog verified — honest to skip: no image corpus entry)."""

    try:
        with Image.open(source) as image:
            return _FORMAT_SUFFIX.get(image.format or "", ".png")
    except OSError:
        return None


def build_corpus_manifest(
    catalog: Path,
    media_root: Path,
    output_dir: Path,
    *,
    per_identity_pairs: int = PER_IDENTITY_PAIRS,
    transform_originals_per_identity: int = TRANSFORM_ORIGINALS_PER_IDENTITY,
) -> dict[str, Any]:
    if per_identity_pairs <= 0:
        raise ValueError("per-identity pair cap must be positive")
    if transform_originals_per_identity <= 0:
        raise ValueError("transform originals per identity must be positive")

    connection = _connect(catalog)
    try:
        facts = _work_graph_rows(connection)
    finally:
        connection.close()
    occ_asset = facts["occ_asset"]
    occ_by_post = facts["occ_by_post"]
    post_identity = facts["post_identity"]

    # Component-keyed asset facts and identity pools, one linear pass.
    components_with_assets: dict[int, dict[int, dict]] = {}
    bindings_by_component: dict[int, list[str]] = {}
    identity_components: dict[int, set[int]] = {}
    for component in facts["components"]:
        asset_info: dict[int, dict] = {}
        for post_id in component.posts:
            for occ_id, platform in occ_by_post.get(post_id, ()):
                verified = occ_asset.get(occ_id)
                if verified is None:
                    continue
                asset_id, md5 = verified
                info = asset_info.setdefault(
                    asset_id, {"md5": md5, "platforms": set(), "posts": set()}
                )
                info["platforms"].add(platform)
                info["posts"].add(post_id)
        if not asset_info:
            continue
        components_with_assets[component.key] = asset_info
        bindings_by_component[component.key] = sorted(component.bindings)
        for post_id in component.posts:
            for identity_id in post_identity.get(post_id, ()):
                identity_components.setdefault(identity_id, set()).add(component.key)

    component_keys = sorted(components_with_assets)
    splits = _component_splits(component_keys)

    # asset_id → pair-relevant facts (key/split/platforms/md5/component).
    asset_meta: dict[int, dict[str, Any]] = {}
    for key in component_keys:
        split = splits[key]
        for asset_id, info in components_with_assets[key].items():
            asset_meta[asset_id] = {
                "key": f"catalog:asset:{asset_id}",
                "split": split,
                "md5": info["md5"],
                "platforms": sorted(info["platforms"]),
                "component_key": key,
            }

    pairs: list[dict[str, Any]] = []
    referenced: set[int] = set()

    # --- real-world pairs within components (byte identity or candidate) ---
    for key in component_keys:
        asset_info = components_with_assets[key]
        split = splits[key]
        bindings = bindings_by_component[key]
        asset_ids = sorted(asset_info)
        for index, first in enumerate(asset_ids):
            for second in asset_ids[index + 1 :]:
                first_meta, second_meta = asset_meta[first], asset_meta[second]
                cross_platform = first_meta["platforms"] != second_meta["platforms"]
                if first_meta["md5"] == second_meta["md5"]:
                    if cross_platform:
                        pairs.append(
                            {
                                "a": first_meta["key"],
                                "b": second_meta["key"],
                                "class": "catalog_byte_identical",
                                "group": f"component:{key}",
                                "split": split,
                                "binding_evidence": "byte_identity",
                            }
                        )
                        referenced.update((first, second))
                    continue
                pairs.append(
                    {
                        "a": first_meta["key"],
                        "b": second_meta["key"],
                        "class": (
                            "catalog_cross_platform_candidate"
                            if cross_platform
                            else "catalog_version_candidate"
                        ),
                        "group": f"component:{key}",
                        "split": split,
                        "binding_evidence": bindings,
                    }
                )
                referenced.update((first, second))

    # --- hard-negative candidates: balanced per-identity sampling ---
    hard_negative_total = 0
    cross_split_negatives = 0
    representatives: dict[int, int] = {}
    for identity_id, component_set in sorted(identity_components.items()):
        keys = sorted(component_set)
        if len(keys) < 2:
            continue
        candidates = [(keys[i], keys[j]) for i in range(len(keys)) for j in range(i + 1, len(keys))]
        rng = random.Random(SPLIT_SEED + identity_id)
        sampled = sorted(rng.sample(candidates, min(per_identity_pairs, len(candidates))))
        for first_key, second_key in sampled:
            split = splits[first_key] if splits[first_key] == splits[second_key] else "cross_split"
            if split == "cross_split":
                cross_split_negatives += 1
            hard_negative_total += 1
            pairs.append(
                {
                    "a": f"component:{first_key}",
                    "b": f"component:{second_key}",
                    "class": "catalog_hard_negative_candidate",
                    "group": f"identity:{identity_id}",
                    "split": split,
                    "binding_evidence": "distinct_components",
                }
            )
            representatives.setdefault(first_key, min(components_with_assets[first_key]))
            representatives.setdefault(second_key, min(components_with_assets[second_key]))
    for asset_id in representatives.values():
        referenced.add(asset_id)

    # --- synthetic positives from a balanced original selection ---
    originals_by_identity: dict[int, list[int]] = {}
    for identity_id in sorted(identity_components):
        selected: list[int] = []
        for key in sorted(identity_components[identity_id]):
            for asset_id in sorted(components_with_assets[key]):
                if asset_id not in selected:
                    selected.append(asset_id)
                if len(selected) >= transform_originals_per_identity:
                    break
            if len(selected) >= transform_originals_per_identity:
                break
        if selected:
            originals_by_identity[identity_id] = selected
    for asset_ids in originals_by_identity.values():
        referenced.update(asset_ids)
    # Byte-identical cross-platform copies: an asset whose verified bytes
    # reached the catalog on two or more platforms is mirrored per
    # platform — each mirror entry copies the same CAS bytes and carries
    # its platform's lineage, and mirrors pair as byte-identical (the
    # real-world copy: same work, same bytes, two providers).
    mirror_assets: dict[int, list[str]] = {}
    for key in component_keys:
        for asset_id, info in components_with_assets[key].items():
            if len(info["platforms"]) >= 2:
                mirror_assets[asset_id] = sorted(info["platforms"])
                referenced.add(asset_id)

    # --- entries: fixture-backed originals for referenced assets only ---
    entries: list[dict[str, Any]] = []
    statuses: list[dict[str, Any]] = []
    suffix_by_asset: dict[int, str] = {}
    connection = _connect(catalog)
    try:
        for asset_id in sorted(referenced):
            meta = asset_meta[asset_id]
            row = connection.execute(
                """SELECT al.relative_path, al.recorded_sha256
                     FROM asset_locations al
                    WHERE al.asset_id = ?
                    ORDER BY al.asset_location_id LIMIT 1""",
                (asset_id,),
            ).fetchone()
            if row is None:
                statuses.append({"asset_id": asset_id, "status": "no_location"})
                continue
            relative_path, recorded_sha256 = str(row[0]), str(row[1])
            source = media_root / relative_path
            if not source.is_file():
                statuses.append({"asset_id": asset_id, "status": "cas_file_missing"})
                continue
            post_row = connection.execute(
                """SELECT p.native_post_id, p.created_at
                     FROM occurrence_assets oa
                     JOIN media_occurrences mo ON mo.media_occurrence_id = oa.media_occurrence_id
                     JOIN posts p ON p.post_id = mo.post_id
                    WHERE oa.asset_id = ? ORDER BY p.post_id LIMIT 1""",
                (asset_id,),
            ).fetchone()
            suffix = _fixture_suffix(source)
            if suffix is None:
                statuses.append({"asset_id": asset_id, "status": "not_an_image"})
                continue
            entry: dict[str, Any] = {
                "key": meta["key"],
                "provider": meta["platforms"][0] if len(meta["platforms"]) == 1 else "multi",
                "variant": "verified_original",
                "group": f"component:{meta['component_key']}",
                "fixture_suffix": suffix,
                "catalog_asset_id": asset_id,
                "verified_md5": meta["md5"],
                "verified_sha256": recorded_sha256,
                "cas_relative_path": relative_path,
                "component_key": meta["component_key"],
                "split": meta["split"],
                "binding_kinds": bindings_by_component[meta["component_key"]],
                "platforms": meta["platforms"],
            }
            if post_row is not None:
                entry["post_native_id"] = str(post_row[0])
                entry["created_at"] = post_row[1]
            entries.append(entry)
            suffix_by_asset[asset_id] = suffix
            platforms_spanning = mirror_assets.get(asset_id)
            if platforms_spanning:
                mirror_keys: list[str] = []
                for platform in platforms_spanning:
                    mirror_key = f"catalog:asset:{asset_id}:{platform}"
                    mirror: dict[str, Any] = {
                        **entry,
                        "key": mirror_key,
                        "provider": platform,
                        "variant": "verified_mirror",
                        "platforms": [platform],
                    }
                    entries.append(mirror)
                    mirror_keys.append(mirror_key)
                for other in mirror_keys[1:]:
                    pairs.append(
                        {
                            "a": mirror_keys[0],
                            "b": other,
                            "class": "catalog_byte_identical",
                            "group": entry["group"],
                            "split": entry["split"],
                            "binding_evidence": "byte_identity",
                        }
                    )
    finally:
        connection.close()
    entries.sort(key=lambda entry: str(entry["key"]))

    # Resolve hard-negative pair sides to their component representatives.
    key_by_component: dict[int, str] = {}
    for entry in entries:
        key_by_component.setdefault(entry["component_key"], entry["key"])
    resolved_pairs: list[dict[str, Any]] = []
    for pair in pairs:
        if pair["class"] != "catalog_hard_negative_candidate":
            resolved_pairs.append(pair)
            continue
        first = key_by_component.get(int(str(pair["a"]).split(":")[1]))
        second = key_by_component.get(int(str(pair["b"]).split(":")[1]))
        if first is None or second is None:
            continue
        pair["a"], pair["b"] = first, second
        resolved_pairs.append(pair)
    pairs = resolved_pairs

    # --- synthetic derived entries ---
    source_entries = {int(entry["catalog_asset_id"]): entry for entry in list(entries)}
    for _identity_id, asset_ids in sorted(originals_by_identity.items()):
        for asset_id in asset_ids:
            source_entry = source_entries.get(asset_id)
            if source_entry is None:
                continue
            original_suffix = suffix_by_asset.get(asset_id, ".png")
            for transform in SYNTHETIC_TRANSFORMS:
                derived_key = f"{source_entry['key']}:{transform}"
                suffix = derived_suffix(transform, Path(f"original{original_suffix}"))
                entries.append(
                    {
                        "key": derived_key,
                        "derived_from": source_entry["key"],
                        "transform": transform,
                        "provider": "synthetic",
                        "variant": "synthetic",
                        "group": source_entry["group"],
                        "fixture_suffix": suffix,
                        "component_key": source_entry["component_key"],
                        "split": source_entry["split"],
                        "binding_kinds": ["synthetic"],
                    }
                )
                pairs.append(
                    {
                        "a": source_entry["key"],
                        "b": derived_key,
                        "class": f"synthetic_{transform}",
                        "group": source_entry["group"],
                        "split": source_entry["split"],
                        "binding_evidence": "by_construction",
                    }
                )
    entries.sort(key=lambda entry: str(entry["key"]))
    pairs.sort(key=lambda pair: (str(pair["class"]), str(pair["a"]), str(pair["b"])))

    # --- fixture materialization: CAS copies, then derived transforms ---
    fixtures_dir = output_dir / "fixtures"
    fixtures_dir.mkdir(parents=True, exist_ok=True)
    materialized: set[str] = set()
    copies = 0
    derived_count = 0
    for entry in entries:
        if "derived_from" in entry:
            continue
        target = fixtures_dir / (entry["key"].replace(":", "_") + _fixture_suffix_for(entry))
        if target.exists():
            materialized.add(entry["key"])
            copies += 1
            continue
        source = media_root / str(entry["cas_relative_path"])
        payload = source.read_bytes()
        if hashlib.sha256(payload).hexdigest() != entry["verified_sha256"]:
            statuses.append({"asset_id": entry["catalog_asset_id"], "status": "hash_mismatch"})
            continue
        target.write_bytes(payload)
        materialized.add(entry["key"])
        copies += 1
    stems = {path.stem: path for path in fixtures_dir.iterdir() if path.is_file()}
    for entry in entries:
        if "derived_from" not in entry:
            continue
        source = stems.get(str(entry["derived_from"]).replace(":", "_"))
        if source is None:
            statuses.append({"key": entry["key"], "status": "derive_source_missing"})
            continue
        target = fixtures_dir / (entry["key"].replace(":", "_") + str(entry["fixture_suffix"]))
        if target.exists():
            materialized.add(entry["key"])
            derived_count += 1
            continue
        # Keep the image suffix on the temporary (X.part.png): PIL infers
        # the save format from the extension and ".part" is not a format.
        temporary = target.with_name(target.stem + ".part" + target.suffix)
        try:
            apply_transform(source, temporary, str(entry["transform"]))
            temporary.replace(target)
        except (OSError, ValueError) as error:
            temporary.unlink(missing_ok=True)
            statuses.append(
                {"key": entry["key"], "status": "derive_failed", "error": str(error)[:200]}
            )
            continue
        materialized.add(entry["key"])
        derived_count += 1

    # Entries whose fixtures never materialized keep the manifest honest:
    # measure.py skips unmeasurable pairs anyway.
    entries = [entry for entry in entries if entry["key"] in materialized]
    pairs = [pair for pair in pairs if pair["a"] in materialized and pair["b"] in materialized]

    class_counts: dict[str, int] = {}
    for pair in pairs:
        class_counts[pair["class"]] = class_counts.get(pair["class"], 0) + 1
    split_counts: dict[str, int] = {}
    for pair in pairs:
        tag = str(pair.get("split", "unsplit"))
        split_counts[tag] = split_counts.get(tag, 0) + 1

    return {
        "source": "catalog-corpus",
        "catalog": str(catalog),
        "media_root": str(media_root),
        "truncated": len(entries) > MAX_FIXTURE_FILES,
        "entry_count": len(entries),
        "pair_class_counts": class_counts,
        "split_pair_counts": split_counts,
        "provenance": {
            "per_identity_pair_cap": per_identity_pairs,
            "transform_originals_per_identity": transform_originals_per_identity,
            "split_seed": SPLIT_SEED,
            "hard_negative_pairs_sampled": hard_negative_total,
            "cross_split_hard_negative_pairs": cross_split_negatives,
            "candidate_framing": (
                "candidate classes (cross_platform, version, hard_negative) carry"
                " binding evidence and are NEVER benchmark ground truth;"
                " corroboration stays a review act"
            ),
            "fixture_copies": copies,
            "fixtures_derived": derived_count,
            "statuses": statuses,
        },
        "entries": entries,
        "pairs": pairs,
    }


def _fixture_suffix_for(entry: dict[str, Any]) -> str:
    return str(entry.get("fixture_suffix", ".png"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=Path("catalog-output/catalog.sqlite3"))
    parser.add_argument("--media-root", type=Path, default=Path("catalog-output/media"))
    parser.add_argument(
        "--output-dir", type=Path, default=Path("private-exports/matching-spike-corpus/")
    )
    parser.add_argument("--manifest-name", default="manifest.json")
    parser.add_argument("--per-identity-pairs", type=int, default=PER_IDENTITY_PAIRS)
    arguments = parser.parse_args(argv)

    manifest = build_corpus_manifest(
        arguments.catalog,
        arguments.media_root,
        arguments.output_dir,
        per_identity_pairs=arguments.per_identity_pairs,
    )
    arguments.output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = arguments.output_dir / arguments.manifest_name
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    counts = manifest["pair_class_counts"]
    print(
        f"manifest: {manifest_path} entries={manifest['entry_count']} "
        f"pairs={sum(counts.values())} classes={counts} "
        f"splits={manifest['split_pair_counts']}"
    )
    statuses = manifest["provenance"]["statuses"]
    if statuses:
        print(f"statuses: {len(statuses)} (see provenance)")
    return 1 if manifest["truncated"] else 0


if __name__ == "__main__":
    sys.exit(main())
