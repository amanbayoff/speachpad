"""Build `manifest.json` and the compressed files of a release.

Usage: make_manifest.py <program folder> <output folder> <base url> [previous manifest]
"""

import hashlib
import json
import lzma
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def digest(data: bytes) -> str:
    """Return the SHA-256 checksum."""
    return hashlib.sha256(data).hexdigest()


def main(program: Path, output: Path, base_url: str, previous: Path | None) -> None:
    """Write the manifest; files known from the previous release are not packed again."""
    root = Path(__file__).parents[1]
    sys.path.insert(0, str(root))
    from speechpad import VERSION

    known = {}
    if previous and previous.exists():
        known = {f["sha256"]: f for f in json.loads(previous.read_text(encoding="utf-8"))["files"].values()}
    output.mkdir(parents=True, exist_ok=True)
    names = sorted(p.relative_to(program).as_posix() for p in program.rglob("*") if p.is_file())
    names = [n for n in names if n != "files.json" and not n.startswith("unins")]
    (program / "files.json").write_text(json.dumps([*names, "files.json"]), encoding="utf-8")

    def pack(name: str) -> tuple[str, dict]:
        data = (program / name).read_bytes()
        checksum = digest(data)
        if checksum in known:
            return name, known[checksum]
        packed = lzma.compress(data, preset=6)
        (output / f"{checksum[:32]}.xz").write_bytes(packed)
        info = {"sha256": checksum, "size": len(data), "packed": len(packed), "packed_sha256": digest(packed)}
        return name, {**info, "url": f"{base_url}/{checksum[:32]}.xz"}

    with ThreadPoolExecutor() as pool:
        files = dict(pool.map(pack, [*names, "files.json"]))
    notes = json.loads((root / "speechpad/changelog.json").read_text(encoding="utf-8"))
    manifest = {"version": VERSION, "notes": notes, "files": files}
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    new = list(output.glob("*.xz"))
    print(f"{len(files)} files, {len(new)} new, {sum(p.stat().st_size for p in new) / 2**20:.1f} MiB to upload")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4]) if len(sys.argv) > 4 else None)
