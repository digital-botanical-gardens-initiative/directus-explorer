"""Nightly gallery refreshes reuse unchanged pictures and never publish a broken snapshot."""

import os
import sys
from collections.abc import Callable
from pathlib import Path
from runpy import run_path

import pytest

SCRIPTS = Path(__file__).parents[1] / "scripts/sample_gallery"


def gallery_script(name: str) -> dict[str, object]:
    sys.path.insert(0, str(SCRIPTS))
    try:
        return run_path(str(SCRIPTS / name))
    finally:
        sys.path.remove(str(SCRIPTS))


EXPORT = gallery_script("export.py")
REFRESH = gallery_script("refresh.py")


def write_picture(root: Path, source: str, content: bytes, modified: int) -> Path:
    path = root / source
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    os.utime(path, (modified, modified))
    return path


def test_unchanged_pictures_are_hard_linked_and_changed_ones_are_copied(tmp_path: Path) -> None:
    reuse = EXPORT["reuse_unchanged"]
    assert callable(reuse)
    previous = tmp_path / "previous"
    destination = tmp_path / "new"
    same = write_picture(previous, "pictures/fung/fung_000001_01.jpg", b"same", 1_700_000_000)
    write_picture(previous, "pictures/fung/fung_000002_01.jpg", b"old", 1_700_000_000)
    write_picture(previous, "pictures/fung/fung_000003_01.jpg", b"edit", 1_700_000_000)
    files = {
        "pictures/fung/fung_000001_01.jpg": (4, 1_700_000_000),
        "pictures/fung/fung_000002_01.jpg": (5, 1_700_000_000),
        "pictures/fung/fung_000003_01.jpg": (4, 1_700_000_900),
        "pictures/fung/fung_000004_01.jpg": (3, 1_700_000_000),
    }

    remaining = reuse(set(files), files, previous, destination)

    assert remaining == {
        "pictures/fung/fung_000002_01.jpg",
        "pictures/fung/fung_000003_01.jpg",
        "pictures/fung/fung_000004_01.jpg",
    }
    linked = destination / "pictures/fung/fung_000001_01.jpg"
    assert linked.stat().st_ino == same.stat().st_ino
    assert not (destination / "pictures/fung/fung_000002_01.jpg").exists()


def catalog(entries: int, photos_per_entry: int) -> dict[str, object]:
    return {"samples": [{"photos": [{}] * photos_per_entry} for _ in range(entries)]}


def test_count_check_accepts_a_five_percent_drop_and_rejects_a_larger_one() -> None:
    check = REFRESH["check_counts"]
    assert callable(check)
    check(catalog(100, 4), catalog(95, 4), 0.05)
    with pytest.raises(RuntimeError, match="photo links"):
        check(catalog(100, 4), catalog(100, 3), 0.05)
    with pytest.raises(RuntimeError, match="sample entries"):
        check(catalog(100, 4), catalog(94, 4), 0.05)


def snapshots(tmp_path: Path) -> tuple[Path, Path, Path]:
    base = tmp_path / "gallery"
    previous = base / "snapshots/20261210T020000Z"
    new = base / "snapshots/20261211T020000Z"
    for snapshot in (previous, new):
        snapshot.mkdir(parents=True)
        (snapshot / "catalog.json").write_text("{}")
    (base / "site").symlink_to(previous)
    return base, previous, new


def test_publishing_switches_the_site_and_removes_the_superseded_snapshot(tmp_path: Path) -> None:
    publish = REFRESH["publish"]
    assert callable(publish)
    base, previous, new = snapshots(tmp_path)
    served: list[Path] = []

    publish(base, new, previous, lambda: served.append((base / "site").resolve()))

    assert served == [new]
    assert (base / "site").resolve() == new
    assert not previous.exists()


def test_a_failed_check_keeps_the_previous_snapshot_serving(tmp_path: Path) -> None:
    publish = REFRESH["publish"]
    assert callable(publish)
    base, previous, new = snapshots(tmp_path)

    def failed_check() -> None:
        raise RuntimeError("The gallery did not serve the new snapshot")

    check: Callable[[], None] = failed_check
    with pytest.raises(RuntimeError, match="did not serve"):
        publish(base, new, previous, check)

    assert (base / "site").resolve() == previous
    assert previous.exists()
    assert not new.exists()
