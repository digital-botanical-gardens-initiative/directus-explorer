"""Export a new gallery snapshot, check it, publish it and remove the superseded snapshot."""

from __future__ import annotations

import argparse
import fcntl
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

BASE = Path.home() / ".local/share/sample-photo-gallery"


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path: Path) -> None:
        super().__init__("localhost", timeout=30)
        self.unix_path = path

    def connect(self) -> None:
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.settimeout(self.timeout)
        connection.connect(str(self.unix_path))
        self.sock = connection


def counts(catalog: dict[str, object]) -> tuple[int, int]:
    """Return the number of sample entries and photo links in a catalog."""
    samples = catalog.get("samples")
    if not isinstance(samples, list) or not all(
        isinstance(sample, dict) and isinstance(sample.get("photos"), list) for sample in samples
    ):
        raise ValueError("Catalog samples must be a list of entries with photo lists")
    return len(samples), sum(len(sample["photos"]) for sample in samples)


def check_counts(previous: dict[str, object], new: dict[str, object], max_drop: float) -> None:
    """Reject a catalog whose sample entries or photo links fell by more than `max_drop`."""
    for label, before, after in zip(
        ("sample entries", "photo links"), counts(previous), counts(new), strict=True
    ):
        if after < before * (1 - max_drop):
            raise RuntimeError(
                f"New snapshot has {after} {label}, down from {before}. "
                "Check the Directus and Nextcloud reads before publishing it."
            )


def publish(base: Path, snapshot: Path, previous: Path | None, verify: Callable[[], None]) -> None:
    """Point `site` at `snapshot`, check it, then delete `previous`.

    A failed check restores `previous` and deletes `snapshot`.
    """
    site = base / "site"
    staged = base / "site-next"
    staged.unlink(missing_ok=True)
    staged.symlink_to(snapshot)
    os.replace(staged, site)
    try:
        verify()
    except Exception:
        if previous:
            staged.symlink_to(previous)
            os.replace(staged, site)
        shutil.rmtree(snapshot)
        raise
    if previous and previous != snapshot and previous.parent == base / "snapshots":
        shutil.rmtree(previous)


def served_generated_at(socket_path: Path) -> str:
    connection = UnixHTTPConnection(socket_path)
    try:
        connection.request("GET", "/catalog.json")
        response = connection.getresponse()
        body = response.read()
    finally:
        connection.close()
    if response.status != 200:
        raise RuntimeError(f"Gallery returned HTTP {response.status} for /catalog.json")
    generated_at = json.loads(body).get("generated_at")
    if not isinstance(generated_at, str):
        raise RuntimeError("The served catalog has no generation time")
    return generated_at


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=BASE)
    parser.add_argument("--env-file", type=Path, help="Directus .env, default BASE/directus.env")
    parser.add_argument("--max-drop", type=float, default=0.05)
    args = parser.parse_args()
    os.umask(0o077)
    base = args.base.resolve()
    env_file = args.env_file or base / "directus.env"
    socket_path = Path(os.environ["XDG_RUNTIME_DIR"]) / "sample-photo-gallery/http.sock"
    with (base / "refresh.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        site = base / "site"
        previous = site.resolve() if site.exists() else None
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        snapshot = base / "snapshots" / stamp
        command = [
            sys.executable,
            str(Path(__file__).with_name("export.py")),
            str(snapshot),
            "--env-file",
            str(env_file),
        ]
        if previous:
            command += ["--previous", str(previous)]
        subprocess.run(command, check=True)
        try:
            new_catalog = json.loads((snapshot / "catalog.json").read_bytes())
            counts(new_catalog)
            if previous:
                check_counts(
                    json.loads((previous / "catalog.json").read_bytes()), new_catalog, args.max_drop
                )
        except (OSError, ValueError, RuntimeError):
            shutil.rmtree(snapshot)
            raise

        def verify() -> None:
            if served_generated_at(socket_path) != new_catalog["generated_at"]:
                raise RuntimeError("The gallery did not serve the new snapshot")

        publish(base, snapshot, previous, verify)
        print(f"Published {snapshot.name} with {counts(new_catalog)[1]} photo links", flush=True)


if __name__ == "__main__":
    main()
