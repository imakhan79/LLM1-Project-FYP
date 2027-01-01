"""Save comparison graphs of original and processed audio."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from matplotlib.figure import Figure
from scipy import signal

from audio.preprocessing import (
    PreprocessingConfig, ProcessedAudio, design_highpass, frequency_spectrum,
)

ORIGINAL_COLOR, PROCESSED_COLOR = "#2563eb", "#7c3aed"


def _save(figure: Figure, path: Path) -> Path:
    figure.savefig(path, dpi=150)
    return path


def save_graphs(
    audio: ProcessedAudio, config: PreprocessingConfig, folder: Path
) -> list[Path]:
    """Save waveform, spectrum, filter response and spectrogram images."""
    folder.mkdir(parents=True, exist_ok=True)
    pairs = (
        ("Original", audio.original, ORIGINAL_COLOR),
        ("Processed", audio.processed, PROCESSED_COLOR),
    )
    rate = audio.sample_rate
    paths = []

    figure = Figure(figsize=(10, 6), layout="constrained")
    for axis, (name, samples, color) in zip(figure.subplots(2, 1, sharex=True), pairs):
        axis.plot(np.arange(samples.size) / rate, samples, color=color, linewidth=0.5)
        axis.set(title=f"{name} waveform", ylabel="Amplitude", ylim=(-1.05, 1.05))
        axis.grid(alpha=0.3)
    axis.set_xlabel("Time (s)")
    paths.append(_save(figure, folder / "waveforms.png"))

    figure = Figure(figsize=(10, 6), layout="constrained")
    for axis, (name, samples, color) in zip(
        figure.subplots(2, 1, sharex=True, sharey=True), pairs
    ):
        frequencies, level = frequency_spectrum(samples, rate)
        axis.semilogx(frequencies[1:], level[1:], color=color, linewidth=0.5)
        axis.set(title=f"{name} spectrum (FFT)", ylabel="Level (dBFS)", xlim=(20, rate / 2))
        axis.set_ylim(-140, 0)
        axis.grid(alpha=0.3, which="both")
    axis.set_xlabel("Frequency (Hz)")
    paths.append(_save(figure, folder / "spectra.png"))

    if config.highpass:
        sos = design_highpass(config.cutoff_hz, rate, config.filter_order)
        points = np.geomspace(10, rate / 2 * 0.999, 2000)
        _, response = signal.sosfreqz(sos, worN=points, fs=rate)
        figure = Figure(figsize=(10, 4), layout="constrained")
        axis = figure.subplots()
        axis.semilogx(points, 20 * np.log10(np.abs(response) + 1e-12), color=PROCESSED_COLOR)
        axis.axvline(config.cutoff_hz, color="gray", linestyle="--",
                     label=f"Cutoff {config.cutoff_hz:g} Hz (-3 dB)")
        axis.set(title=f"Butterworth high-pass response, order {config.filter_order}",
                 xlabel="Frequency (Hz)", ylabel="Gain (dB)", ylim=(-80, 5))
        axis.grid(alpha=0.3, which="both")
        axis.legend()
        paths.append(_save(figure, folder / "filter_response.png"))

    figure = Figure(figsize=(10, 7), layout="constrained")
    axes = figure.subplots(2, 1, sharex=True)
    for axis, (name, samples, _) in zip(axes, pairs):
        size = min(512, samples.size)
        frequencies, times, power = signal.spectrogram(
            samples, rate, nperseg=size, noverlap=size // 2
        )
        image = axis.pcolormesh(
            times, frequencies, 10 * np.log10(power + 1e-14), vmin=-120, vmax=-30,
            cmap="magma", shading="auto", rasterized=True,
        )
        axis.set(title=f"{name} spectrogram", ylabel="Frequency (Hz)")
    axis.set_xlabel("Time (s)")
    figure.colorbar(image, ax=axes, label="Power (dB/Hz)")
    paths.append(_save(figure, folder / "spectrograms.png"))
    return paths
