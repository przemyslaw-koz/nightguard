"""Generate NightGuard built-in alarm WAV assets (stdlib only)."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path


SAMPLE_RATE = 22050
AMPLITUDE = 16000  # below int16 max to avoid clipping


def _fade_envelope(pos: int, length: int, fade: int) -> float:
    if length <= 0:
        return 0.0
    if pos < fade:
        return pos / fade if fade else 1.0
    if pos > length - fade:
        return max(0.0, (length - pos) / fade) if fade else 1.0
    return 1.0


def generate_emergency(duration_seconds: float = 2.0) -> list[int]:
    """Alternating oscillating emergency-style siren."""
    total = int(SAMPLE_RATE * duration_seconds)
    segment = int(SAMPLE_RATE * 0.25)
    freqs = (880.0, 1175.0)
    fade = int(SAMPLE_RATE * 0.02)
    samples: list[int] = []
    for index in range(total):
        freq = freqs[(index // segment) % 2]
        t = index / SAMPLE_RATE
        envelope = _fade_envelope(index % segment, segment, fade)
        samples.append(int(AMPLITUDE * envelope * math.sin(2.0 * math.pi * freq * t)))
    return samples


def generate_fire(duration_seconds: float = 2.0) -> list[int]:
    """Repeated short warning impulses with brief gaps."""
    total = int(SAMPLE_RATE * duration_seconds)
    pulse = int(SAMPLE_RATE * 0.12)
    gap = int(SAMPLE_RATE * 0.05)
    cycle = pulse + gap
    fade = int(SAMPLE_RATE * 0.01)
    samples: list[int] = []
    for index in range(total):
        pos = index % cycle
        if pos >= pulse:
            samples.append(0)
            continue
        envelope = _fade_envelope(pos, pulse, fade)
        t = index / SAMPLE_RATE
        # Dual-frequency chirp-like impulse for a fire-alarm character.
        tone = 0.7 * math.sin(2.0 * math.pi * 1000.0 * t) + 0.3 * math.sin(
            2.0 * math.pi * 1400.0 * t
        )
        samples.append(int(AMPLITUDE * envelope * tone))
    return samples


def generate_industrial(duration_seconds: float = 2.0) -> list[int]:
    """Alternating two-tone industrial warning, slower than the emergency siren."""
    total = int(SAMPLE_RATE * duration_seconds)
    segment = int(SAMPLE_RATE * 0.5)
    freqs = (600.0, 900.0)
    fade = int(SAMPLE_RATE * 0.03)
    samples: list[int] = []
    for index in range(total):
        freq = freqs[(index // segment) % 2]
        t = index / SAMPLE_RATE
        envelope = _fade_envelope(index % segment, segment, fade)
        samples.append(int(AMPLITUDE * envelope * math.sin(2.0 * math.pi * freq * t)))
    return samples


def generate_pulsating(duration_seconds: float = 2.0) -> list[int]:
    """Repeating pulsating warning with gentle frequency variation."""
    total = int(SAMPLE_RATE * duration_seconds)
    samples: list[int] = []
    for index in range(total):
        t = index / SAMPLE_RATE
        pulse = 0.55 + 0.45 * math.sin(2.0 * math.pi * 2.0 * t)
        freq = 750.0 + 80.0 * math.sin(2.0 * math.pi * 1.5 * t)
        # Soft ends of the clip for cleaner looping.
        edge = 1.0
        edge_samples = int(SAMPLE_RATE * 0.03)
        if index < edge_samples:
            edge = index / edge_samples
        elif index > total - edge_samples:
            edge = (total - index) / edge_samples
        samples.append(int(AMPLITUDE * edge * pulse * math.sin(2.0 * math.pi * freq * t)))
    return samples


GENERATORS = {
    "emergency_alarm.wav": generate_emergency,
    "fire_alarm.wav": generate_fire,
    "industrial_alarm.wav": generate_industrial,
    "pulsating_alarm.wav": generate_pulsating,
}


def write_wav(path: Path, samples: list[int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        frames = b"".join(struct.pack("<h", sample) for sample in samples)
        handle.writeframes(frames)


def sounds_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "assets" / "sounds"


def main() -> None:
    output_dir = sounds_dir()
    for filename, generator in GENERATORS.items():
        path = output_dir / filename
        write_wav(path, generator())
        print(f"Wrote {path}")


if __name__ == "__main__":
    main()
