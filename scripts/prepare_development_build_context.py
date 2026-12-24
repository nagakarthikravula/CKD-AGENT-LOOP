"""Assemble manifest-verified minimal Docker build context from explicit allowlist."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

PROHIBITED_DATASET_NAMES = {
    "train.csv",
    "validation.csv",
    "train_optional_targets.csv",
    "validation_optional_targets.csv",
    "final_test.csv",
    "restricted.csv",
}


def prepare_build_context(
    *,
    project_root: Path = REPO_ROOT,
    output_dir: Path,
    allowlist_relpath: str = "runtime/development/build_context_allowlist.json",
) -> dict[str, Any]:
    allow_path = project_root / allowlist_relpath
    allow_data = json.loads(allow_path.read_text(encoding="utf-8"))
    files = allow_data["files"]

    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    payloads: list[dict[str, Any]] = []
    seen_lower: set[str] = set()
    for rel in files:
        if rel.startswith("/") or ".." in Path(rel).parts or ":" in rel:
            raise ValueError(f"Unsafe relative path in allowlist: {rel}")
        low = rel.lower()
        if low in seen_lower:
            raise ValueError(f"Duplicate/case-colliding allowlist path: {rel}")
        seen_lower.add(low)
        if Path(rel).name.lower() in PROHIBITED_DATASET_NAMES or low.startswith(("data/datasets/", ".git/", ".venv/")):
            raise ValueError(f"Prohibited entry in allowlist: {rel}")

        src = project_root / rel
        # Pre-resolution ancestor reparse/symlink check (M1-P4-018)
        for anc in (src, *src.parents):
            if len(anc.parts) <= 1 or anc == project_root.parent:
                break
            if anc.is_symlink():
                raise ValueError(f"Symlink ancestor prohibited in build context: {rel}")
            if anc.exists():
                anc_st = os.lstat(anc)
                if getattr(anc_st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400):
                    raise ValueError(f"Reparse point ancestor prohibited in build context: {rel}")
        if src.is_symlink() or not src.is_file():
            raise ValueError(f"Allowlisted entry missing or symlinked: {rel}")
        st = os.lstat(src)
        if getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400):
            raise ValueError(f"Reparse point prohibited in build context: {rel}")
        if getattr(st, "st_nlink", 1) > 1:
            raise ValueError(f"Hardlink alias prohibited in build context: {rel}")
        resolved_src = src.resolve(strict=True)
        resolved_src.relative_to(project_root.resolve(strict=True))

        dst = output_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        raw = src.read_bytes()
        payloads.append({
            "relative_path": rel,
            "size_bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        })

    # Place Dockerfile at context root alongside runtime/ copy for docker build convenience
    shutil.copy2(project_root / "runtime/development/Dockerfile", output_dir / "Dockerfile")

    manifest = {
        "allowlist_version": allow_data["allowlist_version"],
        "payload_count": len(payloads),
        "prohibited_datasets_included": False,
        "git_metadata_included": False,
        "payloads": payloads,
    }
    manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    (output_dir / "build_context_manifest.json").write_bytes(manifest_bytes)
    manifest["manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prepare verified Docker build context for Stage 4.2.B.")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    m = prepare_build_context(output_dir=args.output_dir)
    print(json.dumps({"status": "PASS", "payload_count": m["payload_count"], "manifest_sha256": m["manifest_sha256"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
