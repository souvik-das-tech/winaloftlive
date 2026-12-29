"""Microphone and speaker."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

import numpy as np
import sounddevice as sd

MIC_RATE = 16_000
SPEAKER_RATE = 24_000
_BLOCK = MIC_RATE // 25  # 40 ms


def loudness(pcm: bytes) -> float:
    """Return the level of 16-bit sound, from 0 (silence) to 1 (loud speech)."""
    samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    if not samples.size:
        return 0.0
    rms = float(np.sqrt(np.mean(samples * samples))) / 32768
    return min(1.0, max(0.0, (20 * np.log10(rms + 1e-6) + 55) / 40))


class Microphone:
    """Streams 40 ms blocks of 16-bit mono sound to a callback."""

    def __init__(self, on_sound: Callable[[bytes], None]) -> None:
        self._on_sound = on_sound
        self._stream: sd.RawInputStream | None = None

    def start(self) -> None:
        """Open the default microphone.

        Raises:
            RuntimeError: There is none, or Windows does not allow it.
        """
        if self._stream:
            return
        try:
            stream = sd.RawInputStream(
                samplerate=MIC_RATE,
                blocksize=_BLOCK,
                channels=1,
                dtype="int16",
                callback=lambda data, *_: self._on_sound(bytes(data)),
            )
            stream.start()
        except Exception as error:
            raise RuntimeError(
                "The microphone did not open. Check that one is connected and that Windows "
                "Settings > Privacy > Microphone allows desktop apps."
            ) from error
        self._stream = stream

    def stop(self) -> None:
        """Close the microphone."""
        stream, self._stream = self._stream, None
        if stream:
            stream.close()


class Speaker:
    """Plays the spoken reply. New sound is added to the end."""

    def __init__(self) -> None:
        self._buffer = bytearray()
        self._lock = threading.Lock()
        self._stream: sd.RawOutputStream | None = None
        self._last_sound = 0.0
        self._echo = 0.6

    @property
    def playing(self) -> bool:
        """Whether sound is coming out, or stopped so recently that the room still echoes."""
        return time.monotonic() - self._last_sound < self._echo

    def _fill(self, out: object, *_: object) -> None:
        with self._lock:
            chunk = bytes(self._buffer[: len(out)])
            del self._buffer[: len(out)]
        if chunk:
            self._last_sound = time.monotonic()
        out[:] = chunk.ljust(len(out), b"\0")

    def play(self, pcm: bytes) -> None:
        """Add 24 kHz 16-bit mono sound."""
        if self._stream is None:
            self._stream = sd.RawOutputStream(
                samplerate=SPEAKER_RATE, channels=1, dtype="int16", callback=self._fill
            )
            self._stream.start()
            # Sound leaves the speaker later than it leaves the buffer.
            self._echo = 0.5 + self._stream.latency
        with self._lock:
            self._buffer += pcm
        self._last_sound = time.monotonic()

    def silence(self) -> None:
        """Drop what has not been played yet."""
        with self._lock:
            self._buffer.clear()

    def close(self) -> None:
        """Stop and let go of the device."""
        self.silence()
        stream, self._stream = self._stream, None
        if stream:
            stream.close()
