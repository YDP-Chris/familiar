"""Speech with Piper, fast enough to talk over a fight.

Starting Piper loads its 63 MB voice model, about 0.6 s on the Deck before it says
a word. So one Piper process stays running (its --json-input mode reads one line of
text at a time and writes one WAV per line), and an answer is said a sentence at a
time: the first sentence plays as soon as it is made, and the next is made while it
plays. Measured on the Deck: a cold Piper took 0.9 to 1.0 s for a sentence, a
running one 0.1 to 0.45 s.

A new answer cuts off the one still playing, so the latest answer is always the one
heard. If the running Piper fails, a line is made the old way, one process per line.
"""

import json
import re
import select
import subprocess
import threading
import time
import wave
from pathlib import Path

MAKE_TIMEOUT = 15  # seconds for one line; a stuck Piper is restarted


class Piper:
    """One running Piper process, shared by answers and cues (one line at a time)."""

    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.key: tuple[str, str] | None = None
        self.lock = threading.Lock()

    def _start(self, bin_path: str, voice: str, out_dir: Path) -> None:
        self.stop()
        out_dir.mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen(
            [bin_path, "--model", voice, "--json-input", "--output_dir", str(out_dir)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1)
        self.key = (bin_path, voice)

    def stop(self) -> None:
        if self.proc is not None:
            try:
                self.proc.kill()
                self.proc.wait(timeout=2)
            except Exception:
                pass
        self.proc = None

    def _make_running(self, bin_path: str, voice: str, text: str, path: Path) -> bool:
        if (self.proc is None or self.proc.poll() is not None
                or self.key != (bin_path, voice)):
            self._start(bin_path, voice, path.parent)
        proc = self.proc
        path.unlink(missing_ok=True)
        proc.stdin.write(json.dumps({"text": text, "output_file": str(path)}) + "\n")
        proc.stdin.flush()
        ready, _, _ = select.select([proc.stdout], [], [], MAKE_TIMEOUT)
        if not ready or not proc.stdout.readline():
            raise RuntimeError("Piper did not answer")
        return path.exists()

    def make(self, bin_path: str, voice: str, text: str, path: Path) -> bool:
        """Write text as speech to path. True if the file was made."""
        with self.lock:
            try:
                if self._make_running(bin_path, voice, text, path):
                    return True
            except Exception:
                self.stop()
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(f".{threading.get_ident()}.part")
        subprocess.run([bin_path, "--model", voice, "--output_file", str(part)],
                       input=text.encode(), check=False, capture_output=True,
                       timeout=MAKE_TIMEOUT * 2)
        if part.exists():
            part.replace(path)
            return True
        return False


piper = Piper()


def sentences(text: str) -> list[str]:
    """The text cut after each sentence, so the first can play before the rest is made."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p.strip()]
    return parts or [text]


def join_wavs(parts: list[Path], out: Path) -> None:
    """One WAV from the pieces (same voice, so the same format), for the repeat button."""
    tmp = out.with_suffix(".part")
    with wave.open(str(tmp), "wb") as dst:
        for i, p in enumerate(parts):
            with wave.open(str(p), "rb") as src:
                if i == 0:
                    dst.setparams(src.getparams())
                dst.writeframes(src.readframes(src.getnframes()))
    tmp.replace(out)


class Speaker:
    """Says answers a sentence at a time; a new answer cuts off the old one."""

    def __init__(self, play_cmd: tuple[str, ...] = ("pw-play",)):
        self.play_cmd = play_cmd
        self.generation = 0
        self.player: subprocess.Popen | None = None
        self.lock = threading.Lock()

    def _play(self, gen: int, wav: Path) -> subprocess.Popen | None:
        with self.lock:
            if gen != self.generation:
                return None
            self.player = subprocess.Popen([*self.play_cmd, str(wav)],
                                           stdin=subprocess.DEVNULL,
                                           stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL)
            return self.player

    def cut_off(self) -> int:
        """Stop what is playing; returns the new generation."""
        with self.lock:
            self.generation += 1
            if self.player is not None and self.player.poll() is None:
                self.player.kill()
            self.player = None
            return self.generation

    def say(self, bin_path: str, voice: str, text: str, out: Path) -> float | None:
        """Say text; returns the time the first sound started (time.monotonic()), or
        None if no audio was made. The rest plays on a thread; out ends up holding
        the whole answer for the repeat button."""
        gen = self.cut_off()
        pieces = sentences(text)
        wavs = [out.with_name(f"{out.stem}-{i}.wav") for i in range(len(pieces))]
        if not piper.make(bin_path, voice, pieces[0], wavs[0]):
            return None
        first = self._play(gen, wavs[0])
        started = time.monotonic()
        if len(pieces) == 1:
            join_wavs(wavs, out)
            return started
        threading.Thread(target=self._rest, args=(gen, bin_path, voice, pieces, wavs, out,
                                                  first), daemon=True).start()
        return started

    def _rest(self, gen, bin_path, voice, pieces, wavs, out, playing) -> None:
        made = [wavs[0]]
        for piece, wav in zip(pieces[1:], wavs[1:], strict=True):
            if gen != self.generation or not piper.make(bin_path, voice, piece, wav):
                break
            made.append(wav)
            if playing is not None:
                playing.wait()
            playing = self._play(gen, wav)
        try:
            join_wavs(made, out)
        except (OSError, wave.Error):
            pass


speaker = Speaker()
