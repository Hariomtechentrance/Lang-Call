"""Cuts a live microphone stream into whole utterances (sentences).

The phone streams raw audio continuously in small pieces. Speech recognition needs a
complete sentence: transcribing each piece on its own cuts words in half. This collects
audio while the person speaks and hands over the whole utterance once they pause.

Speech is told from silence by loudness (RMS energy) against a noise floor that adapts
to the room, so it needs no extra libraries.
"""
import math
from array import array
from collections import deque
from typing import List, Optional

SAMPLE_RATE = 16000
BYTES_PER_SAMPLE = 2                                         # 16-bit PCM, mono
FRAME_MS = 30
FRAME_BYTES = SAMPLE_RATE * FRAME_MS // 1000 * BYTES_PER_SAMPLE   # 960


def frame_rms(frame: bytes) -> float:
    samples = array("h", frame)          # little-endian int16, same as Android's PCM16
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


class UtteranceSegmenter:
    def __init__(
        self,
        min_rms: float = 300.0,     # quieter than this is never speech
        noise_ratio: float = 3.0,   # speech must be this many times louder than the room
        start_ms: int = 90,         # this much continuous speech starts an utterance
        end_silence_ms: int = 700,  # a pause this long ends it
        min_speech_ms: int = 250,   # utterances with less speech are coughs or clicks
        max_ms: int = 12000,        # cut long monologues so the listener isn't kept waiting
        preroll_ms: int = 300,      # keep audio from just before the start: first syllables are soft
    ):
        self.min_rms = min_rms
        self.noise_ratio = noise_ratio
        self.start_frames = max(1, start_ms // FRAME_MS)
        self.end_frames = max(1, end_silence_ms // FRAME_MS)
        self.min_speech_frames = max(1, min_speech_ms // FRAME_MS)
        self.max_frames = max_ms // FRAME_MS
        self.noise_floor = 100.0
        self._pending = b""
        self._preroll: deque = deque(maxlen=max(1, preroll_ms // FRAME_MS))
        self._utterance: List[bytes] = []
        self._run = 0            # consecutive loud frames before an utterance starts
        self._silence = 0        # consecutive quiet frames inside an utterance
        self._speech_frames = 0
        self.in_speech = False

    def _is_loud(self, rms: float) -> bool:
        return rms > max(self.min_rms, self.noise_floor * self.noise_ratio)

    def feed(self, pcm: bytes) -> List[bytes]:
        """Add audio; returns the utterances that finished in it (usually none or one)."""
        done: List[bytes] = []
        data = self._pending + pcm
        whole = len(data) - len(data) % FRAME_BYTES
        self._pending = data[whole:]
        for i in range(0, whole, FRAME_BYTES):
            finished = self._frame(data[i:i + FRAME_BYTES])
            if finished:
                done.append(finished)
        return done

    def _frame(self, frame: bytes) -> Optional[bytes]:
        rms = frame_rms(frame)
        loud = self._is_loud(rms)

        if not self.in_speech:
            if not loud:
                # Track the room's background level only while nobody is speaking
                self.noise_floor = 0.95 * self.noise_floor + 0.05 * rms
            self._preroll.append(frame)
            self._run = self._run + 1 if loud else 0
            if self._run >= self.start_frames:
                self.in_speech = True
                self._utterance = list(self._preroll)
                self._preroll.clear()
                self._speech_frames = self._run
                self._silence = 0
            return None

        self._utterance.append(frame)
        if loud:
            self._speech_frames += 1
            self._silence = 0
        else:
            self._silence += 1
        if self._silence >= self.end_frames or len(self._utterance) >= self.max_frames:
            return self._finish()
        return None

    def _finish(self) -> Optional[bytes]:
        audio = b"".join(self._utterance)
        enough = self._speech_frames >= self.min_speech_frames
        self._utterance = []
        self._run = self._silence = self._speech_frames = 0
        self.in_speech = False
        return audio if enough else None

    def flush(self) -> Optional[bytes]:
        """End of stream: hand over a half-finished utterance, if it has enough speech."""
        return self._finish() if self.in_speech else None
