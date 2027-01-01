"""Tests for signal processing and recording."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import sounddevice
import soundfile
from scipy import signal

from audio.preprocessing import (
    PreprocessingConfig, add_noise, clipping_ratio, design_highpass, detect_voice_activity,
    frequency_spectrum, normalize_peak, preprocess, preprocess_file, remove_dc_offset,
    resample, snr_db, to_mono,
)
from audio.noise_reduction import spectral_subtraction
from audio.recorder import (
    Recorder, RecorderState, RecordingError, default_microphone_name,
)
from audio.visualization import save_graphs

RATE = 16_000


def tone(frequency: float, seconds: float = 1.0, rate: int = RATE, amplitude: float = 0.5):
    return amplitude * np.sin(2 * np.pi * frequency * np.arange(int(seconds * rate)) / rate)


def test_butterworth_matches_theory() -> None:
    frequencies = [40.0, 80.0, 1000.0]
    _, response = signal.sosfreqz(design_highpass(80, RATE), worN=frequencies, fs=RATE)
    theory = [-10 * np.log10(1 + (80 / f) ** 8) for f in frequencies]
    assert 20 * np.log10(np.abs(response)) == pytest.approx(theory, abs=0.05)


@pytest.mark.parametrize("cutoff", [0, 8000])
def test_invalid_cutoff(cutoff: float) -> None:
    with pytest.raises(ValueError):
        design_highpass(cutoff, RATE)


def test_mono_dc_and_normalization() -> None:
    assert to_mono(np.array([[1.0, 0.0], [0.0, 0.5]])).tolist() == [0.5, 0.25]
    assert remove_dc_offset(tone(100) + 0.3).mean() == pytest.approx(0, abs=1e-12)
    assert np.abs(normalize_peak(tone(100), -6)).max() == pytest.approx(10 ** (-6 / 20))
    assert not normalize_peak(np.zeros(10)).any()


def test_resampling_keeps_duration_and_removes_aliases() -> None:
    assert resample(tone(440, rate=48_000), 48_000).size == RATE
    assert np.abs(resample(tone(12_000, rate=48_000), 48_000)[500:-500]).max() < 0.01


def test_fft_finds_frequency_and_level() -> None:
    frequencies, level = frequency_spectrum(tone(440), RATE)
    peak = int(np.argmax(level))
    assert frequencies[peak] == pytest.approx(440)
    assert level[peak] == pytest.approx(20 * np.log10(0.5), abs=0.1)


def test_clipping() -> None:
    assert clipping_ratio(np.array([0.0, 1.0, -1.0, 0.5])) == 0.5


def test_voice_activity_times() -> None:
    noise = np.random.default_rng(1).normal(0, 0.001, RATE * 3)
    noise[RATE : 2 * RATE] += tone(300)
    (start, end), = detect_voice_activity(noise, RATE)
    assert (start, end) == pytest.approx((1.0, 2.0), abs=0.04)


def test_controlled_snr_and_noise_reduction() -> None:
    clean = np.concatenate([np.zeros(RATE), tone(500, 1), np.zeros(RATE)])
    noisy = add_noise(clean, 10)
    assert snr_db(clean, noisy) == pytest.approx(10, abs=0.01)
    cleaned = spectral_subtraction(noisy, RATE)
    assert cleaned.shape == noisy.shape
    assert snr_db(clean, cleaned) > 10


def test_pipeline_keeps_timing_and_source(tmp_path: Path) -> None:
    source = tmp_path / "in.wav"
    samples = np.zeros(RATE * 2)
    samples[RATE : RATE + 800] = tone(1000, 0.05)
    soundfile.write(source, samples, RATE)
    before = source.read_bytes()
    config = PreprocessingConfig(noise_reduction=True)
    result = preprocess_file(source, tmp_path / "out.wav", config)
    assert result.processed.size == result.original.size
    onset = np.flatnonzero(np.abs(result.processed) > 0.3)[0] / RATE
    assert onset == pytest.approx(1.0, abs=0.005)
    assert source.read_bytes() == before
    with pytest.raises(FileExistsError):
        preprocess_file(source, tmp_path / "out.wav", config)
    assert all(path.stat().st_size > 5000 for path in save_graphs(result, config, tmp_path))


def test_empty_audio_is_rejected() -> None:
    with pytest.raises(ValueError):
        preprocess(np.zeros(0), RATE)


class FakeStream:
    """Stand-in for a microphone. These tests never open real hardware."""

    def __init__(self, callback, **_):
        self.callback = callback

    def start(self):
        pass

    def close(self):
        pass

    def send(self, value: float, frames: int = 1600):
        data = np.full((frames, 1), value, dtype=np.float32)
        self.callback(data, frames, None, SimpleNamespace(input_overflow=False))


@pytest.fixture
def fake_microphone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sounddevice, "InputStream", FakeStream)
    monkeypatch.setattr(sounddevice, "check_input_settings", lambda **_: None)


def test_record_pause_resume_stop(tmp_path: Path, fake_microphone: None) -> None:
    recorder = Recorder()
    recorder.start(tmp_path / "a.wav")
    recorder._stream.send(0.5)
    assert recorder.level_dbfs == pytest.approx(-6.02, abs=0.01)
    recorder.pause()
    recorder._stream.send(0.9)
    recorder.resume()
    recorder._stream.send(0.25)
    assert recorder.duration == pytest.approx(0.2)
    samples, rate = soundfile.read(recorder.stop())
    assert (rate, samples.size) == (RATE, 3200)
    assert samples.max() == pytest.approx(0.5, abs=0.001)
    assert recorder.state is RecorderState.IDLE


def test_recording_never_overwrites(tmp_path: Path, fake_microphone: None) -> None:
    path = tmp_path / "a.wav"
    path.write_bytes(b"keep")
    with pytest.raises(RecordingError, match="overwrite"):
        Recorder().start(path)
    assert path.read_bytes() == b"keep"


def test_unsupported_rate_uses_device_rate(
    tmp_path: Path, fake_microphone: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(**_):
        raise sounddevice.PortAudioError("rate")

    monkeypatch.setattr(sounddevice, "check_input_settings", refuse)
    monkeypatch.setattr(sounddevice, "query_devices", lambda *_: {"default_samplerate": 48000.0})
    recorder = Recorder()
    recorder.start(tmp_path / "a.wav")
    recorder._stream.send(0.1)
    assert soundfile.info(recorder.stop()).samplerate == 48_000


def test_invalid_recorder_transitions() -> None:
    for action in (Recorder().pause, Recorder().resume, Recorder().stop):
        with pytest.raises(RecordingError):
            action()


@pytest.mark.parametrize(("amplitude", "silent"), [(0.0002, True), (0.1, False)])
def test_silent_recording_is_detected(amplitude: float, silent: bool) -> None:
    recorder = Recorder()
    recorder._on_audio(np.full((1600, 1), amplitude, dtype="float32"), 1600, None,
                       SimpleNamespace(input_overflow=False))
    assert recorder.nearly_silent is silent


def test_default_microphone_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sounddevice, "query_devices", lambda **_: {"name": "Stereo Mix"})
    assert default_microphone_name() == "Stereo Mix"

    def missing(**_):
        raise sounddevice.PortAudioError("no device")
    monkeypatch.setattr(sounddevice, "query_devices", missing)
    assert default_microphone_name() == ""
