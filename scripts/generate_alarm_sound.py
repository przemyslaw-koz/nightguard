"""Generate the NightGuard emergency alarm WAV asset (stdlib only)."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path


SAMPLE_RATE = 22050
DURATION_SECONDS = 2.0
AMPLITUDE = 16000  # below int16 max to avoid clipping


def generate_samples(duration_seconds: float = DURATION_SECONDS) -> list[int]:
    """Create an oscillating two-tone siren-like pattern with minimal silence."""
    total = int(SAMPLE_RATE * duration_seconds)
    samples: list[int] = []
    # Alternate between two frequencies every 0.25s within the loopable clip.
    segment = int(SAMPLE_RATE * 0.25)
    freqs = (880.0, 1175.0)
    for index in range(total):
        freq = freqs[(index // segment) % 2]
        t = index / SAMPLE_RATE
        # Soft attack/decay within each segment to reduce clicks when looping.
        pos = index % segment
        envelope = 1.0
        fade = int(SAMPLE_RATE * 0.02)
        if pos < fade:
            envelope = pos / fade
        elif pos > segment - fade:
            envelope = (segment - pos) / fade
        value = AMPLITUDE * envelope * math.sin(2.0 * math.pi * freq * t)
        samples.append(int(value))
    return samples


def write_wav(path: Path, samples: list[int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        frames = b"".join(struct.pack("<h", sample) for sample in samples)
        handle.writeframes(frames)


def default_output_path() -> Path:
    return Path(__file__).resolve().parent.parent / "assets" / "sounds" / "emergency_alarm.wav"


def main() -> None:
    output = default_output_path()
    write_wav(output, generate_samples())
    print(f"Wrote {output}")


if __name__ == "__main__":
    main()
