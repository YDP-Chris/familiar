import json
import os
from datetime import datetime

import cleanup


def shot(folder, stamp, size=10):
    path = folder / f"{stamp}_1.jpg"
    path.write_bytes(b"x" * size)
    thumb = folder / "thumbnails" / path.name
    thumb.parent.mkdir(exist_ok=True)
    thumb.write_bytes(b"t")
    return path


def ts(stamp):
    return datetime.strptime(stamp, "%Y%m%d%H%M%S").timestamp()


def setup(tmp_path):
    game = tmp_path / "123" / "760" / "remote" / "2344520" / "screenshots"
    other = tmp_path / "123" / "760" / "remote" / "999" / "screenshots"
    game.mkdir(parents=True)
    other.mkdir(parents=True)
    return game, other


def test_taken_at_reads_the_steam_name(tmp_path):
    path = tmp_path / "20261211220315_1.jpg"
    path.write_bytes(b"x")
    assert cleanup.taken_at(path) == ts("20261211220315")


def test_taken_at_falls_back_to_mtime(tmp_path):
    path = tmp_path / "custom.jpg"
    path.write_bytes(b"x")
    os.utime(path, (1000, 1000))
    assert cleanup.taken_at(path) == 1000


def test_stale_only_takes_old_game_shots_not_pending(tmp_path):
    game, other = setup(tmp_path)
    old = shot(game, "20261211220000")
    pending = shot(game, "20261211220100")
    newer = shot(game, "20261211230000")
    other_game = shot(other, "20261211210000")
    keep = game / "keep"
    keep.mkdir()
    (keep / "20261211200000_1.jpg").write_bytes(b"x")
    updated = ts("20261211224922")
    found = cleanup.stale(tmp_path, ["2344520"], updated, {str(pending)},
                          now=ts("20261212000000"))
    assert found == [old]
    assert newer.exists() and other_game.exists()


def test_stale_skips_shots_from_the_last_ten_minutes(tmp_path):
    game, _ = setup(tmp_path)
    shot(game, "20261211224500")
    found = cleanup.stale(tmp_path, ["2344520"], ts("20261211224922"), set(),
                          now=ts("20261211225000"))
    assert found == []


def test_delete_removes_image_and_thumbnail(tmp_path):
    game, _ = setup(tmp_path)
    path = shot(game, "20261211220000", size=100)
    freed = cleanup.delete([path])
    assert not path.exists() and not (game / "thumbnails" / path.name).exists()
    assert freed == 101


def test_pending_images_reads_the_review_queue(tmp_path):
    f = tmp_path / "pending_review.json"
    f.write_text(json.dumps({"last_build": 1, "shots": [{"image": "/a.jpg", "screen": "x"}]}))
    assert cleanup.pending_images(f) == {"/a.jpg"}
    assert cleanup.pending_images(tmp_path / "missing.json") == set()
