import time
import wave

import numpy as np
import pytest
from conftest import FakeClient, make_message

import voice
import watcher

R4 = {"voice_button_byte": 13, "voice_button_mask": 0x04}


def report(r4: bool) -> bytes:
    data = bytearray(64)
    data[0:3] = voice.DECK_REPORT_HEADER
    data[5] = 0x37  # counter bits change all the time; they must not matter
    if r4:
        data[13] |= 0x04
    return bytes(data)


def test_grip_down_reads_r4_bit():
    assert voice.grip_down(report(True), 13, 0x04) is True
    assert voice.grip_down(report(False), 13, 0x04) is False


def test_grip_down_ignores_other_reports():
    assert voice.grip_down(bytes(64), 13, 0x04) is None
    assert voice.grip_down(voice.DECK_REPORT_HEADER, 13, 0x04) is None


class FakeTranscriber:
    def warm_up(self):
        pass


def test_hold_for_matches_screenshot_near_the_press():
    listener = voice.GripListener({**R4}, FakeTranscriber())
    assert listener.hold_for(time.time(), 3.0) is None
    pressed = time.time()
    listener.last = voice.Hold(pressed)
    assert listener.hold_for(pressed + 0.6, 3.0) is listener.last
    assert listener.hold_for(pressed + 10, 3.0) is None


def test_hold_seconds_after_release():
    hold = voice.Hold(100.0)
    hold.released = 102.5
    assert hold.seconds == pytest.approx(2.5)


def write_wav(path, rate, samples, channels=1):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.asarray(samples, dtype=np.int16).tobytes())


def test_load_wav_16k_keeps_16k_audio(tmp_path):
    path = tmp_path / "a.wav"
    write_wav(path, 16000, [0, 16384, -16384, 0] * 400)
    audio = voice.load_wav_16k(path)
    assert audio.dtype == np.float32 and len(audio) == 1600
    assert audio.max() == pytest.approx(0.5)


def test_load_wav_16k_resamples_and_mixes_down(tmp_path):
    path = tmp_path / "b.wav"
    write_wav(path, 32000, [1000, 1000] * 32000, channels=2)  # 1 s of stereo at 32 kHz
    audio = voice.load_wav_16k(path)
    assert len(audio) == 16000


def test_question_text():
    assert watcher.question_text(None) == watcher.DEFAULT_QUESTION
    asked = watcher.question_text("is this ring better")
    assert '"is this ring better"' in asked and "out loud" in asked


def test_ask_sends_the_spoken_question(tmp_path):
    image = tmp_path / "s.jpg"
    image.write_bytes(b"\xff\xd8fake")
    client = FakeClient(make_message({"screen": "item_tooltip", "text": "Salvage it."}))
    cfg = {"model": "claude-haiku-5-5", "max_tokens": 300, "live_effort": "low",
           "active_build": "whirlwind-barbarian"}
    watcher.ask(client, cfg, image, "should I salvage this")
    content = client.messages.calls[0]["messages"][0]["content"]
    assert '"should I salvage this"' in content[1]["text"]


def test_l5_bit_is_read_separately_from_r4():
    data = bytearray(64)
    data[0:3] = voice.DECK_REPORT_HEADER
    data[9] |= 0x80
    assert voice.grip_down(bytes(data), 9, 0x80) is True
    assert voice.grip_down(bytes(data), 13, 0x04) is False


def test_repeat_last_replays_banner_and_audio(tmp_path, monkeypatch):
    wav = tmp_path / "latest.wav"
    wav.write_bytes(b"RIFF")
    shown, played = [], []
    monkeypatch.setattr(watcher, "_last_said", ("Salvage it.", wav))
    monkeypatch.setattr(watcher, "show_banner", lambda cfg, text: shown.append(text))
    monkeypatch.setattr(watcher.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(watcher.subprocess, "Popen", lambda args, **k: played.append(args))
    watcher.repeat_last({})
    assert shown == ["Salvage it."] and played == [["pw-play", str(wav)]]


def test_repeat_last_does_nothing_before_any_answer(monkeypatch):
    monkeypatch.setattr(watcher, "_last_said", None)
    monkeypatch.setattr(watcher, "show_banner", lambda *a: pytest.fail("no banner expected"))
    watcher.repeat_last({})
