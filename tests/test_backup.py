"""Tests for the backup after each recap (familiar/backup.py), against a local bare repo."""

import subprocess

import backup


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def setup(tmp_path):
    remote = tmp_path / "remote.git"
    git("init", "-q", "--bare", "-b", "main", str(remote), cwd=tmp_path)
    data = tmp_path / "data"
    git("init", "-q", "-b", "main", str(data), cwd=tmp_path)
    git("config", "user.name", "Test", cwd=data)
    git("config", "user.email", "t@example.com", cwd=data)
    git("remote", "add", "origin", str(remote), cwd=data)
    build_file = tmp_path / "whirlwind-barbarian.md"
    build_file.write_text("# Build\n- Main hand: Reaver.\n")
    recaps = tmp_path / "recaps"
    recaps.mkdir()
    (recaps / "20261212-092138.md").write_text("# Recap\n")
    return remote, data, build_file, {"recaps": recaps, "reviews": tmp_path / "none"}


def test_backup_commits_and_pushes_only_changes(tmp_path):
    remote, data, build_file, folders = setup(tmp_path)
    assert backup.run(build_file, folders, data) == "2 files, build file changed"
    log = subprocess.run(["git", "-C", str(remote), "log", "--oneline"],
                         capture_output=True, text=True).stdout
    assert len(log.splitlines()) == 1
    assert (data / "builds" / "whirlwind-barbarian.md").exists()
    assert (data / "recaps" / "20261212-092138.md").exists()
    assert backup.run(build_file, folders, data) is None          # nothing new
    (folders["recaps"] / "20261212-120000.md").write_text("# Recap 2\n")
    assert backup.run(build_file, folders, data) == "1 file"


def test_backup_does_nothing_without_the_data_folder(tmp_path):
    assert backup.run(tmp_path / "b.md", {}, tmp_path / "missing") is None


def test_backup_takes_the_target_build_file_too(tmp_path):
    remote, data, build_file, folders = setup(tmp_path)
    target = tmp_path / "whirlwind-barbarian-crit.md"
    target.write_text("# Crit\n## Paragon\n- Twister on Carnage.\n")
    assert backup.run([build_file, target], folders, data) == "3 files, build file changed"
    assert (data / "builds" / "whirlwind-barbarian-crit.md").read_text() == target.read_text()
    target.write_text("# Crit\n## Paragon\n- Twister level 15.\n")
    assert backup.run([build_file, target], folders, data) == "1 file, build file changed"
