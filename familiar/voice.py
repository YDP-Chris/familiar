"""Hold-to-talk: hold a back grip, ask a question out loud, get an answer about the screen.

How it fits together:
- Steam Input binds the grip (R4 by default) to Screenshot, so pressing it takes
  the screenshot as usual.
- GripListener reads the Deck controller's raw HID reports, read only, and sees
  the same grip go down and up. Nothing is ever sent to the controller or game.
- While the grip is held, pw-record records the microphone.
- On release, Whisper (faster-whisper, local, on the CPU) turns the recording
  into text, and the watcher asks about the screenshot with that question.
"""

import importlib.util
import os
import select
import signal
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np

import paths


def talk_available() -> bool:
    """faster-whisper is installed. A plugin install gets it only with the hold to talk
    add-on; without it hold to talk stays off whatever the setting says."""
    return importlib.util.find_spec("faster_whisper") is not None

CACHE_DIR = paths.CACHE
QUESTION_WAV = CACHE_DIR / "question.wav"
HIDRAW_SYS = Path("/sys/class/hidraw")

# Deck controller input reports start with these bytes (report type 0x09).
DECK_REPORT_HEADER = bytes([0x01, 0x00, 0x09])


def find_controller() -> list[Path]:
    """hidraw devices that belong to the Deck's built-in controller."""
    devices = []
    for h in sorted(HIDRAW_SYS.glob("hidraw*")):
        try:
            if "Steam Controller" in (h / "device/uevent").read_text():
                devices.append(Path("/dev") / h.name)
        except OSError:
            pass
    return devices


def grip_down(report: bytes, byte: int, mask: int) -> bool | None:
    """Whether the grip is held in this report, or None if it is not an input report."""
    if len(report) <= byte or not report.startswith(DECK_REPORT_HEADER):
        return None
    return bool(report[byte] & mask)


def _in_thread(fn):
    """Run fn on its own thread, so slow work never stalls reading the controller."""
    def start():
        threading.Thread(target=fn, daemon=True).start()
    return start


class Hold:
    """One press of the grip: when it went down, when it came up, and the recording."""

    def __init__(self, pressed: float):
        self.pressed = pressed
        self.released: float | None = None
        self.done = threading.Event()

    @property
    def seconds(self) -> float:
        return (self.released or time.time()) - self.pressed


class GripListener(threading.Thread):
    """Watches the back grips. Only ever reads the controller.

    - Talk grip (R4): records the mic while held, if a transcriber is given.
    - Repeat grip (L5): calls on_repeat when pressed.
    - Capture grips (L4 and R4): call on_capture when pressed.
    """

    def __init__(self, cfg: dict, transcriber: "Transcriber | None", on_repeat=None,
                 on_capture=None, on_report=None):
        super().__init__(daemon=True, name="grip-listener")
        self.byte = cfg["voice_button_byte"]
        self.mask = cfg["voice_button_mask"]
        self.transcriber = transcriber
        self.cfg = cfg
        self.on_report = on_report  # sees every report (the session recorder)
        # (byte, mask, on_down, on_up); each tracks its own held state.
        self.buttons = []
        if transcriber is not None:
            self.buttons.append((self.byte, self.mask, self._pressed, self._released))
        if on_repeat and cfg.get("repeat_button_byte") is not None:
            self.buttons.append((cfg["repeat_button_byte"], cfg["repeat_button_mask"],
                                 _in_thread(on_repeat), None))
        if on_capture:
            for byte, mask in cfg.get("capture_buttons", []):
                self.buttons.append((byte, mask, _in_thread(on_capture), None))
        self.lock = threading.Lock()
        self.last: Hold | None = None
        self._rec: subprocess.Popen | None = None

    def run(self) -> None:
        while True:
            try:
                self._listen()
            except Exception as e:  # device went away (sleep, reconnect): try again
                print(f"familiar: grip listener: {e}", file=sys.stderr, flush=True)
            time.sleep(2)

    def _listen(self) -> None:
        fds = []
        for dev in find_controller():
            try:
                fds.append(os.open(dev, os.O_RDONLY | os.O_NONBLOCK))
            except OSError:
                pass
        if not fds:
            raise RuntimeError("no readable Steam Controller hidraw device")
        held = [False] * len(self.buttons)
        try:
            while True:
                ready, _, _ = select.select(fds, [], [], 5)
                for fd in ready:
                    self.dispatch(os.read(fd, 64), held)
        finally:
            for fd in fds:
                os.close(fd)

    def dispatch(self, report: bytes, held: list[bool]) -> None:
        """Call each grip's handler when it goes down or comes up in this report."""
        if self.on_report:
            self.on_report(report)
        for i, (byte, mask, on_down, on_up) in enumerate(self.buttons):
            down = grip_down(report, byte, mask)
            if down is None or down == held[i]:
                continue
            held[i] = down
            handler = on_down if down else on_up
            if handler:
                handler()

    def _pressed(self) -> None:
        if not self.cfg.get("voice_enabled", True):  # switched off in the panel
            return
        if not talk_available():
            return
        hold = Hold(time.time())
        with self.lock:
            self.last = hold
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        QUESTION_WAV.unlink(missing_ok=True)
        self._rec = subprocess.Popen(
            ["pw-record", "--rate", "16000", "--channels", "1", "--format", "s16",
             str(QUESTION_WAV)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.transcriber.warm_up()  # load Whisper while the player is talking

    def _released(self) -> None:
        rec, self._rec = self._rec, None
        if rec:
            rec.send_signal(signal.SIGINT)  # lets pw-record finish the WAV header
            try:
                rec.wait(timeout=2)
            except subprocess.TimeoutExpired:
                rec.kill()
        with self.lock:
            hold = self.last
        if hold:
            hold.released = time.time()
            hold.done.set()

    def hold_for(self, shot_time: float, window: float) -> Hold | None:
        """The grip press that took a screenshot at shot_time, if there was one."""
        with self.lock:
            hold = self.last
        if hold and -window <= shot_time - hold.pressed <= window:
            return hold
        return None


def load_wav_16k(path: Path) -> np.ndarray:
    """Mono float32 samples at 16 kHz, which is what Whisper wants."""
    with wave.open(str(path), "rb") as w:
        rate, channels = w.getframerate(), w.getnchannels()
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    audio = audio.astype(np.float32) / 32768
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    if rate != 16000:
        positions = np.arange(0, len(audio), rate / 16000)
        audio = np.interp(positions, np.arange(len(audio)), audio).astype(np.float32)
    return audio


class Transcriber:
    """Local Whisper. Loaded on first use and dropped after a while unused, to save memory."""

    def __init__(self, cfg: dict):
        self.model_name = cfg["whisper_model"]
        self.idle_unload = cfg["whisper_idle_unload_seconds"]
        self._model = None
        self._last_used = 0.0
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                from faster_whisper import WhisperModel  # heavy import, only when needed

                self._model = WhisperModel(self.model_name, device="cpu",
                                           compute_type="int8", cpu_threads=4)
            self._last_used = time.time()
            return self._model

    def warm_up(self) -> None:
        threading.Thread(target=self._load, daemon=True).start()

    def transcribe(self, path: Path) -> str:
        model = self._load()
        segments, _ = model.transcribe(load_wav_16k(path), language="en", beam_size=1,
                                       vad_filter=True)
        return " ".join(s.text.strip() for s in segments).strip()

    def unload_if_idle(self) -> None:
        with self._lock:
            if self._model is not None and time.time() - self._last_used > self.idle_unload:
                self._model = None
