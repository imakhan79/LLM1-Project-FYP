"""Optional noise reduction by spectral subtraction."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from scipy import signal


def spectral_subtraction(
    samples: NDArray[np.float64], sample_rate: int, strength: float = 1.5, floor: float = 0.1
) -> NDArray[np.float64]:
    """Reduce steady background noise.

    The noise spectrum is the average of the quietest 10% of frames, so the
    method suits fans and hum but not changing noise. It can distort speech and
    does not always improve recognition, so compare results with and without it.

    Args:
        samples: Mono signal.
        sample_rate: Samples per second.
        strength: Multiple of the noise estimate to subtract.
        floor: Smallest gain, which limits "musical noise" artefacts.
    """
    size = int(0.032 * sample_rate)
    if samples.size < size * 4:
        return samples.copy()
    _, _, spectrum = signal.stft(samples, sample_rate, nperseg=size)
    magnitude = np.abs(spectrum)
    energy = np.sum(magnitude**2, axis=0)
    quiet = energy <= np.percentile(energy, 10)
    noise = magnitude[:, quiet].mean(axis=1, keepdims=True)
    gain = np.maximum(1 - strength * noise / np.maximum(magnitude, 1e-12), floor)
    _, cleaned = signal.istft(spectrum * gain, sample_rate, nperseg=size)
    return cleaned[: samples.size]
