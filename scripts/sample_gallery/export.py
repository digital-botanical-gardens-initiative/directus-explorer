"""Export a private static gallery from Directus and the Nextcloud sample photo folders."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from catalog import build_catalog

from directus_explorer.config import load_settings
from directus_explorer.directus import DirectusClient

ARCHIVE = "/var/www/html/data/emi/files/output"
ROOTS = ("pictures", "pictures_raw")
CONTAINER = ["docker", "exec", "-i", "--user", "www-data", "--workdir", ARCHIVE, "nextcloud_app"]
MAPPING = Path("/media/data/qfieldcloud_data/data/picture_map.json")


def photo_files() -> dict[str, tuple[int, int]]:
    """Map each archived JPEG to its size in bytes and modification time in whole seconds."""
    output = subprocess.check_output(
        [*CONTAINER, "find", *ROOTS, "-type", "f", "-iname", "*.jpg", "-printf", r"%s %T@ %p\0"],
        timeout=120,
    )
    files: dict[str, tuple[int, int]] = {}
    for entry in output.split(b"\0"):
        if entry:
            size, modified, name = entry.split(b" ", 2)
            files[os.fsdecode(name)] = (int(size), int(float(modified)))
    return files


def reuse_unchanged(
    sources: set[str], files: dict[str, tuple[int, int]], previous: Path, destination: Path
) -> set[str]:
    """Hard-link pictures whose size and modification time match the previous snapshot.

    Returns the pictures that still need copying from the archive.
    """
    remaining: set[str] = set()
    for source in sorted(sources):
        candidate = previous / source
        try:
            status = candidate.lstat()
        except FileNotFoundError:
            remaining.add(source)
            continue
        if stat.S_ISREG(status.st_mode) and (status.st_size, int(status.st_mtime)) == files[source]:
            target = destination / source
            target.parent.mkdir(parents=True, exist_ok=True)
            os.link(candidate, target)
        else:
            remaining.add(source)
    return remaining


def copy_selected(sources: set[str], destination: Path) -> None:
    """Read only catalogued JPEGs from Nextcloud into the static export, keeping their times."""
    if not sources:
        return
    with tempfile.TemporaryFile() as names:
        for source in sorted(sources):
            path = PurePosixPath(source)
            if path.parts[0] not in ROOTS or ".." in path.parts or path.suffix.lower() != ".jpg":
                raise ValueError(f"Unexpected archive path {source!r}")
            names.write(os.fsencode(source) + b"\0")
        names.seek(0)
        command = [*CONTAINER, "tar", "--create", "--file=-", "--null", "--no-recursion",
                   "--hard-dereference", "--files-from=-"]
        with subprocess.Popen(command, stdin=names, stdout=subprocess.PIPE) as process:
            assert process.stdout is not None
            pending = sources.copy()
            try:
                with tarfile.open(fileobj=process.stdout, mode="r|", bufsize=256 * 1024) as stream:
                    for member in stream:
                        if member.name not in pending or not member.isfile():
                            raise ValueError(f"Unexpected archive member {member.name!r}")
                        pending.remove(member.name)
                        target = destination / member.name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        image = stream.extractfile(member)
                        assert image is not None
                        with image, target.open("xb") as output:
                            shutil.copyfileobj(image, output, length=256 * 1024)
                        os.utime(target, (member.mtime, member.mtime))
                process.stdout.close()
                if process.wait(timeout=30) or pending:
                    raise RuntimeError(f"Incomplete export, {len(pending)} pictures outstanding")
            finally:
                process.stdout.close()
                if process.poll() is None:
                    process.kill()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New private website directory")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument(
        "--previous", type=Path, help="Published snapshot whose unchanged pictures are hard-linked"
    )
    args = parser.parse_args()
    os.umask(0o077)
    destination = args.destination.resolve()
    if destination.exists():
        parser.error("Destination already exists. Choose a new snapshot directory.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    previous = args.previous.resolve() / "media" if args.previous else None
    if previous and previous.stat().st_dev != destination.parent.stat().st_dev:
        parser.error("The previous snapshot must be on the same file system as the destination.")
    client = DirectusClient(load_settings(args.env_file))
    client._authenticate()
    records = client._get_items("Field_Data", "*")
    files = photo_files()
    catalog = build_catalog(records, list(files), json.loads(MAPPING.read_bytes()))
    catalog["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    samples = catalog["samples"]
    sources = {photo["source"] for sample in samples for photo in sample["photos"]}
    if not records or not sources or not sources.issubset(files):
        raise ValueError("Missing field records or invalid image selection")
    with tempfile.TemporaryDirectory(dir=destination.parent) as staging:
        site = Path(staging) / "site"
        media = site / "media"
        media.mkdir(parents=True)
        missing = reuse_unchanged(sources, files, previous, media) if previous else sources
        print(
            f"{len(records)} field records, {len(samples)} sample entries, "
            f"{len(sources)} distinct pictures, {len(sources) - len(missing)} reused, "
            f"{len(missing)} to copy",
            flush=True,
        )
        copy_selected(missing, media)
        (site / "catalog.json").write_text(
            json.dumps(catalog, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
        shutil.copyfile(Path(__file__).with_name("index.html"), site / "index.html")
        site.rename(destination)
    print(f"Published private snapshot at {destination}")


if __name__ == "__main__":
    main()
