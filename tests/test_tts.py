"""Tests for speech (familiar/tts.py). Piper and pw-play are faked."""

import threading
import time
import wave
from pathlib import Path

import pytest

import tts


def write_wav(path, frames=b"\x00\x01" * 100):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(frames)


def test_sentences():
    assert tts.sentences("Keep it. Higher crit than your ring!  Salvage the rest?") == [
        "Keep it.", "Higher crit than your ring!", "Salvage the rest?"]
    assert tts.sentences("War Cry is up.") == ["War Cry is up."]
    assert tts.sentences("No stop at the end") == ["No stop at the end"]
    assert tts.sentences("Crit 22.5% is low. Swap it.") == ["Crit 22.5% is low.", "Swap it."]


def test_join_wavs(tmp_path):
    a, b, out = tmp_path / "a.wav", tmp_path / "b.wav", tmp_path / "out.wav"
    write_wav(a, b"\x01\x00" * 10)
    write_wav(b, b"\x02\x00" * 20)
    tts.join_wavs([a, b], out)
    with wave.open(str(out), "rb") as w:
        assert w.getnframes() == 30 and w.getframerate() == 22050


class FakePlayer:
    def __init__(self, cmd, **kw):
        self.wav = cmd[-1]
        self.killed = False
        self.done = threading.Event()
        PLAYED.append(self)

    def poll(self):
        return 0 if self.done.is_set() else None

    def wait(self):
        self.done.wait(2)

    def kill(self):
        self.killed = True
        self.done.set()


PLAYED: list = []


@pytest.fixture
def fake_speech(monkeypatch):
    PLAYED.clear()
    made = []

    def make(bin_path, voice, text, path):
        made.append(text)
        write_wav(path)
        return True

    monkeypatch.setattr(tts.piper, "make", make)
    monkeypatch.setattr(tts.subprocess, "Popen", FakePlayer)
    return made


def test_first_sentence_plays_before_the_rest_is_made(tmp_path, fake_speech):
    speaker = tts.Speaker()
    out = tmp_path / "latest.wav"
    assert speaker.say("piper", "v.onnx", "Keep it. Swap the ring.", out) is not None
    assert len(PLAYED) == 1 and PLAYED[0].wav.endswith("latest-0.wav")
    PLAYED[0].done.set()  # the first sentence finishes; the second follows
    for _ in range(100):
        if len(PLAYED) == 2 and out.exists():
            break
        time.sleep(0.01)
    assert fake_speech == ["Keep it.", "Swap the ring."]
    assert PLAYED[1].wav.endswith("latest-1.wav")
    assert out.exists()  # the whole answer, for the repeat button


def test_a_new_answer_cuts_off_the_old_one(tmp_path, fake_speech):
    speaker = tts.Speaker()
    speaker.say("piper", "v.onnx", "Old answer. Still talking. And more.", tmp_path / "a.wav")
    old = PLAYED[0]
    speaker.say("piper", "v.onnx", "New answer.", tmp_path / "b.wav")
    assert old.killed
    time.sleep(0.05)
    assert [Path(p.wav).name for p in PLAYED] == ["a-0.wav", "b-0.wav"]  # no more of the old


def test_no_audio_means_no_first_sound(tmp_path, monkeypatch):
    monkeypatch.setattr(tts.piper, "make", lambda *a: False)
    assert tts.Speaker().say("piper", "v.onnx", "Hi.", tmp_path / "x.wav") is None


def test_piper_falls_back_to_one_process_per_line(tmp_path, monkeypatch):
    def broken(*a, **kw):
        raise OSError("no running piper")

    def one_shot(cmd, input=None, **kw):
        write_wav(Path(cmd[cmd.index("--output_file") + 1]))

    p = tts.Piper()
    monkeypatch.setattr(tts.subprocess, "Popen", broken)
    monkeypatch.setattr(tts.subprocess, "run", one_shot)
    out = tmp_path / "line.wav"
    assert p.make("piper", "v.onnx", "Wrath is up.", out)
    assert out.exists() and not list(tmp_path.glob("*.part"))
