"""Digital signal processing for speech. Every step preserves timing and length."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import gcd
from pathlib import Path

import numpy as np
import soundfile
from numpy.typing import NDArray
from scipy import signal

from audio.converter import SAMPLE_RATE
from audio.noise_reduction import spectral_subtraction

Audio = NDArray[np.float64]


@dataclass(frozen=True)
class PreprocessingConfig:
    """Processing options."""

    highpass: bool = True
    cutoff_hz: float = 80.0
    filter_order: int = 4
    noise_reduction: bool = False
    normalize: bool = True
    peak_dbfs: float = -1.0


@dataclass(frozen=True)
class ProcessedAudio:
    """Original and processed signals on the same timeline."""

    original: Audio
    processed: Audio
    sample_rate: int
    clipping_ratio: float
    steps: list[str] = field(default_factory=list)


def to_mono(samples: NDArray) -> Audio:
    """Average the channels of a (frames, channels) array."""
    data = np.asarray(samples, dtype=np.float64)
    return data if data.ndim == 1 else data.mean(axis=1)


def resample(samples: Audio, source_rate: int, target_rate: int = SAMPLE_RATE) -> Audio:
    """Resample with the anti-aliasing filter built into resample_poly."""
    if source_rate <= 0 or target_rate <= 0:
        raise ValueError("Sample rates must be positive.")
    if source_rate == target_rate:
        return samples.copy()
    divisor = gcd(source_rate, target_rate)
    return signal.resample_poly(samples, target_rate // divisor, source_rate // divisor)


def remove_dc_offset(samples: Audio) -> Audio:
    """Subtract the mean value."""
    return samples - samples.mean() if samples.size else samples.copy()


def design_highpass(cutoff_hz: float, sample_rate: int, order: int = 4) -> NDArray:
    """Design a Butterworth high-pass filter as second-order sections."""
    if not 0 < cutoff_hz < sample_rate / 2:
        raise ValueError("The cutoff must be between 0 Hz and the Nyquist frequency.")
    return signal.butter(order, cutoff_hz, btype="highpass", fs=sample_rate, output="sos")


def highpass_filter(
    samples: Audio, sample_rate: int, cutoff_hz: float = 80.0, order: int = 4
) -> Audio:
    """Apply the filter once, in the forward direction.

    Forward-backward filtering would double the effective order. The delay of a
    single pass is only a few milliseconds at speech frequencies.
    """
    return signal.sosfilt(design_highpass(cutoff_hz, sample_rate, order), samples)


def normalize_peak(samples: Audio, peak_dbfs: float = -1.0) -> Audio:
    """Scale so the largest sample reaches peak_dbfs. Silence is unchanged."""
    if peak_dbfs > 0:
        raise ValueError("The peak cannot be above 0 dBFS.")
    peak = np.max(np.abs(samples), initial=0.0)
    return samples.copy() if peak < 1e-9 else samples * (10 ** (peak_dbfs / 20) / peak)


def clipping_ratio(samples: Audio, level: float = 0.999) -> float:
    """Return the fraction of samples at or near full scale."""
    return float(np.mean(np.abs(samples) >= level)) if samples.size else 0.0


def detect_voice_activity(
    samples: Audio, sample_rate: int, frame_seconds: float = 0.03, margin_db: float = 10.0
) -> list[tuple[float, float]]:
    """Find intervals whose energy is margin_db above the quietest frames.

    This simple energy detector is for analysis and teaching. It cannot tell
    speech from other loud sounds. Transcription uses Whisper's Silero detector.
    """
    size = int(frame_seconds * sample_rate)
    count = samples.size // size if size else 0
    if count == 0:
        return []
    frames = samples[: count * size].reshape(count, size)
    energy_db = 10 * np.log10(np.mean(frames**2, axis=1) + 1e-12)
    threshold = max(np.percentile(energy_db, 10) + margin_db, -60.0)
    edges = np.diff(np.concatenate(([0], (energy_db > threshold).astype(int), [0])))
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    return [(s * size / sample_rate, e * size / sample_rate) for s, e in zip(starts, ends)]


def frequency_spectrum(samples: Audio, sample_rate: int) -> tuple[Audio, Audio]:
    """Return FFT frequencies and amplitude in dB, using a Hann window."""
    if samples.size == 0:
        raise ValueError("The signal is empty.")
    window = np.hanning(samples.size) if samples.size > 2 else np.ones(samples.size)
    amplitude = 2 * np.abs(np.fft.rfft(samples * window)) / window.sum()
    return np.fft.rfftfreq(samples.size, 1 / sample_rate), 20 * np.log10(amplitude + 1e-12)


def snr_db(clean: Audio, degraded: Audio) -> float:
    """Measure SNR against a time-aligned clean reference.

    Only valid when a true reference exists, such as noise added in a controlled
    experiment. It cannot be measured from an ordinary recording alone.
    """
    if clean.shape != degraded.shape or clean.size == 0:
        raise ValueError("The signals must be non-empty and have the same length.")
    signal_power, noise_power = np.mean(clean**2), np.mean((degraded - clean) ** 2)
    if signal_power == 0:
        raise ValueError("The reference signal is silent.")
    return float("inf") if noise_power == 0 else float(10 * np.log10(signal_power / noise_power))


def add_noise(clean: Audio, target_snr_db: float, seed: int = 0) -> Audio:
    """Add white noise at an exact SNR for controlled experiments."""
    noise = np.random.default_rng(seed).standard_normal(clean.size)
    noise_power = np.mean(clean**2) / 10 ** (target_snr_db / 10)
    return clean + noise * np.sqrt(noise_power / np.mean(noise**2))


def preprocess(
    samples: NDArray, sample_rate: int, config: PreprocessingConfig = PreprocessingConfig()
) -> ProcessedAudio:
    """Run the processing chain and keep the 16 kHz original for comparison."""
    raw = to_mono(samples)
    if raw.size == 0:
        raise ValueError("The audio is empty.")
    original = resample(raw, sample_rate)
    processed = remove_dc_offset(original)
    steps = ["mono", f"resample to {SAMPLE_RATE} Hz", "DC offset removal"]
    if config.highpass:
        processed = highpass_filter(
            processed, SAMPLE_RATE, config.cutoff_hz, config.filter_order
        )
        steps.append(f"Butterworth high-pass {config.cutoff_hz:g} Hz, order {config.filter_order}")
    if config.noise_reduction:
        processed = spectral_subtraction(processed, SAMPLE_RATE)
        steps.append("spectral subtraction")
    if config.normalize:
        processed = normalize_peak(processed, config.peak_dbfs)
        steps.append(f"peak normalization to {config.peak_dbfs:g} dBFS")
    return ProcessedAudio(original, processed, SAMPLE_RATE, clipping_ratio(raw), steps)


def preprocess_file(
    source: Path, destination: Path, config: PreprocessingConfig = PreprocessingConfig()
) -> ProcessedAudio:
    """Process a WAV into a new file without changing the source."""
    if destination.exists():
        raise FileExistsError(f"Will not overwrite existing file: {destination}")
    samples, rate = soundfile.read(source, dtype="float64")
    result = preprocess(samples, rate, config)
    destination.parent.mkdir(parents=True, exist_ok=True)
    soundfile.write(
        destination, np.clip(result.processed, -1, 1), SAMPLE_RATE, subtype="PCM_16"
    )
    return result
