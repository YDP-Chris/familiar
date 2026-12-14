import watcher

CFG = {"banner": True, "banner_python": "/usr/bin/python3",
       "banner_min_seconds": 6, "banner_max_seconds": 14}


def test_banner_seconds_scales_with_length_within_limits():
    assert watcher.banner_seconds(CFG, "Salvage it.") == 6
    medium = " ".join(["word"] * 20)  # 3 + 7 = 10 s
    assert watcher.banner_seconds(CFG, medium) == 10
    assert watcher.banner_seconds(CFG, " ".join(["word"] * 200)) == 14


def test_show_banner_off_starts_nothing(monkeypatch):
    started = []
    monkeypatch.setattr(watcher.subprocess, "Popen", lambda *a, **k: started.append(a))
    watcher.show_banner({**CFG, "banner": False}, "hi")
    assert started == []


def test_display_env_keeps_a_valid_xauthority(tmp_path, monkeypatch):
    xauth = tmp_path / "xauth_abc"
    xauth.write_text("x")
    monkeypatch.setenv("XAUTHORITY", str(xauth))
    monkeypatch.setenv("DISPLAY", ":0")
    env = watcher.display_env()
    assert env["XAUTHORITY"] == str(xauth) and env["DISPLAY"] == ":0"


def test_display_env_in_game_mode_drops_a_stale_xauthority(monkeypatch):
    monkeypatch.setenv("XAUTHORITY", "/run/user/1000/xauth_gone")
    monkeypatch.setenv("DISPLAY", ":1")
    env = watcher.display_env(gamescope=True)
    assert env["DISPLAY"] == ":0" and "XAUTHORITY" not in env


def test_show_banner_adds_gamescope_flag_in_game_mode(monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(watcher.capture, "gamescope_env", lambda: {"X": "1"})
    monkeypatch.setattr(watcher, "BANNER_SCRIPT", tmp_path / "banner.py")
    (tmp_path / "banner.py").write_text("")
    python = tmp_path / "python3"
    python.write_text("")
    monkeypatch.setattr(watcher.subprocess, "Popen", lambda args, **k: started.append(args))
    monkeypatch.setattr(watcher, "_banner_proc", None)
    watcher.show_banner({**CFG, "banner_python": str(python)}, "Keep it. More Fury.")
    assert started and started[0][-1] == "--gamescope"
