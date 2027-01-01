"""Start MeetMind AI. Without a command, the desktop application opens.

Examples:
    python main.py
    python main.py demo
    python main.py process meeting.mp3 --provider claude --save
    python main.py record --seconds 20
    python main.py dsp meeting.mp3 --noise-reduction
    python main.py register
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Sequence

from ai.providers import DEMO_SEGMENTS, ProviderError, SummaryProvider, create_provider
from ai.schemas import MeetingSummary
from ai.summarizer import ConsentRequiredError, Summarizer
from ai.verifier import EvidenceVerifier, VerificationReport
from audio.converter import ConversionError, convert_to_wav
from audio.preprocessing import PreprocessingConfig, preprocess_file
from audio.recorder import Recorder, RecordingError, list_microphones
from audio.visualization import save_graphs
from config.settings import PRIVATE_DIR, Settings, SettingsError, load_settings
from database.authentication import AuthenticationService
from database.meetings import MeetingRepository
from database.supabase_client import DatabaseError, create_supabase
from dictionary.matcher import DictionaryError, KeywordMatch, KeywordMatcher, load_dictionary
from speech.timestamps import (
    Segment, TranscriptError, format_timestamp, load_transcript, save_transcript,
)
from speech.transcriber import Transcriber, TranscriptionError

EXPECTED_ERRORS = (
    ProviderError, ConsentRequiredError, ConversionError, SettingsError, DatabaseError,
    DictionaryError, TranscriptError, TranscriptionError, RecordingError,
)


def ask_yes(question: str) -> bool:
    """Ask a yes/no question. Anything except yes means no."""
    return input(f"{question} [yes/no]: ").strip().lower() in {"y", "yes"}


def analyze(
    segments: Sequence[Segment], provider: SummaryProvider
) -> tuple[list[KeywordMatch], MeetingSummary, VerificationReport]:
    """Match keywords, summarize and verify a transcript."""
    keywords = load_dictionary()
    matches = KeywordMatcher(keywords).match(segments)
    consent = provider.is_cloud and ask_yes(
        f"Send this transcript to the cloud service '{provider.name}'? The provider "
        "may retain it for a limited time."
    )
    minutes = Summarizer(provider).summarize(segments, matches, cloud_consent=consent)
    return matches, minutes, EvidenceVerifier(segments, keywords).verify(minutes)


def print_transcript(segments: Sequence[Segment], matches: Sequence[KeywordMatch]) -> None:
    """Print the transcript and keyword matches."""
    print("\nTRANSCRIPT")
    for segment in segments:
        print(f"  {segment.id:>3} [{format_timestamp(segment.start)}] {segment.text}")
    print("\nKEYWORDS")
    for match in matches:
        print(f"  {match.canonical} <- '{match.matched_text}' "
              f"({match.match_type} {match.confidence:.0f}%, segment {match.segment_id})")


def print_result(
    segments: Sequence[Segment], matches: Sequence[KeywordMatch], report: VerificationReport,
    minutes: MeetingSummary,
) -> None:
    """Print the transcript, keywords, minutes and verification results."""
    print_transcript(segments, matches)
    times = {segment.id: format_timestamp(segment.start) for segment in segments}
    print("\nMINUTES")
    for claim in report.claims:
        cited = ", ".join(f"{i}@{times.get(i, '?')}" for i in claim.evidence) or "none"
        print(f"  {claim.claim_type.upper():10} {claim.text} [evidence: {cited}]")
        for warning in claim.warnings:
            print(f"             ! {warning}")
    for action in minutes.actions:
        print(f"  ASSIGNED   {action.task} | owner: {action.owner} | deadline: {action.deadline}")
    for question in minutes.open_questions:
        print(f"  QUESTION   {question}")
    print("\nVERIFICATION")
    print(f"  Evidence references valid: {'yes' if report.references_valid else 'NO'}")
    for omission in report.omissions:
        print(f"  ! {omission}")
    print("  Valid references do not prove the meaning is correct. Human review: pending.")


def record(path: Path, seconds: float, device: int | None) -> None:
    """Record from a microphone. Ctrl+C stops early and keeps the audio."""
    recorder = Recorder()
    recorder.start(path, device)
    print("Recording. Press Ctrl+C to stop early.")
    try:
        while recorder.duration < seconds:
            time.sleep(0.2)
            print(f"\r  {recorder.duration:5.1f} s  {recorder.level_dbfs:6.1f} dBFS",
                  end="", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        recorder.stop()
    print(f"\nRecording saved: {path}")
    if recorder.overflowed:
        print("Warning: the computer was too slow and some audio was lost.")


def run_dsp(source: Path, output: Path, config: PreprocessingConfig) -> Path:
    """Process audio, save comparison graphs and return the processed file."""
    wav = output / "audio_16k.wav"
    if not wav.exists():
        convert_to_wav(source, wav)
    try:
        result = preprocess_file(wav, output / "audio_processed.wav", config)
    except ValueError as error:
        raise ConversionError(f"Cannot process audio: {error}") from error
    print("DSP steps: " + " -> ".join(result.steps))
    print(f"Clipped samples: {result.clipping_ratio:.3%}")
    for path in save_graphs(result, config, output):
        print(f"Graph saved: {path}")
    return output / "audio_processed.wav"


def sign_in(settings: Settings) -> MeetingRepository:
    """Prompt for credentials and return a repository for that user."""
    client = create_supabase(settings)
    email = input("Email: ")
    AuthenticationService(client).login(email, getpass.getpass("Password (hidden): "))
    return MeetingRepository(client)


def read_segments(source: Path, output: Path, settings: Settings, args) -> list[Segment]:
    """Load a transcript JSON, or convert and transcribe a media file."""
    if source.suffix.lower() == ".json":
        return load_transcript(source)
    wav = convert_to_wav(source, output / "audio_16k.wav")
    if args.preprocess:
        wav = run_dsp(source, output, PreprocessingConfig(noise_reduction=args.noise_reduction))
    print(f"Transcribing with Whisper {args.whisper_model}. This can take several minutes.")

    def show(fraction: float) -> None:
        print(f"\r  {fraction:.0%}", end="", flush=True)

    transcriber = Transcriber(args.whisper_model, settings.whisper_device)
    segments = transcriber.transcribe(wav, args.language, show)
    print()
    if not segments:
        raise TranscriptionError("No speech was detected.")
    return segments


def run(args: argparse.Namespace) -> None:
    """Execute the selected command."""
    settings = load_settings()
    if args.command == "register":
        service = AuthenticationService(create_supabase(settings))
        name, email = input("Full name: "), input("Email: ")
        password = getpass.getpass("New password (hidden): ")
        if password != getpass.getpass("Repeat password: "):
            raise DatabaseError("The passwords do not match.")
        pending = service.register(email, password, name)
        print("Check your email to confirm the account." if pending else "Account created.")
        return
    if args.command == "history":
        for meeting in sign_in(settings).history():
            print(f"{meeting['meeting_date'][:16]}  {meeting['status']:11} {meeting['title']}")
        return

    output = PRIVATE_DIR / datetime.now().strftime("%Y%m%d_%H%M%S")
    if args.command == "microphones":
        for microphone in list_microphones():
            print(f"{microphone.index:>3}  {microphone.name}  ({microphone.default_rate} Hz)")
        return
    if args.command == "record":
        record(output / "recording.wav", args.seconds, args.device)
        return
    if args.command == "dsp":
        run_dsp(args.file, output, PreprocessingConfig(
            cutoff_hz=args.cutoff, noise_reduction=args.noise_reduction))
        return

    is_demo = args.command == "demo"
    if is_demo:
        print("*** DEMO: built-in sample data, not real AI output ***")
    transcript_only = not is_demo and args.provider == "none"
    if transcript_only and args.save:
        raise ProviderError("--save needs an AI provider.")
    provider = None if transcript_only else create_provider(
        "demo" if is_demo else args.provider, settings
    )
    repository = sign_in(settings) if args.save else None
    if is_demo:
        segments, title = list(DEMO_SEGMENTS), "Demo meeting (sample data)"
    else:
        segments = read_segments(args.file, output, settings, args)
        title = args.title or args.file.stem
    # Save first, so a failed summary never loses a long transcription.
    save_transcript(segments, output / "transcript.json")
    print(f"Transcript saved: {output / 'transcript.json'}")

    if provider is None:
        print_transcript(segments, KeywordMatcher(load_dictionary()).match(segments))
        return
    matches, minutes, report = analyze(segments, provider)
    print_result(segments, matches, report, minutes)
    result = {
        "provider": provider.name, "model": provider.model,
        "minutes": minutes.model_dump(), "keyword_matches": [asdict(m) for m in matches],
        "verification": asdict(report),
    }
    path = output / "minutes.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nMinutes saved: {path}")
    if repository:
        meeting_id = repository.save_result(
            title, segments, matches, minutes, report, provider.name, provider.model
        )
        print(f"Saved to Supabase: meeting {meeting_id}")


def build_parser() -> argparse.ArgumentParser:
    """Define the command-line interface."""
    parser = argparse.ArgumentParser(description="MeetMind AI. Opens the desktop app without a command.")
    commands = parser.add_subparsers(dest="command")
    demo = commands.add_parser("demo", help="run offline with sample data")
    process = commands.add_parser("process", help="process audio, video or transcript JSON")
    process.add_argument("file", type=Path)
    process.add_argument("--provider", choices=("claude", "ollama", "none"), default="claude",
                         help="none: transcript and keywords only")
    process.add_argument("--whisper-model", choices=("base", "small", "medium"), default="small")
    process.add_argument("--language", choices=("ur", "en"), help="default: detect")
    process.add_argument("--title")
    process.add_argument("--preprocess", action="store_true", help="transcribe DSP output")
    dsp = commands.add_parser("dsp", help="process audio and save graphs")
    dsp.add_argument("file", type=Path)
    dsp.add_argument("--cutoff", type=float, default=80.0, help="high-pass cutoff in Hz")
    for command in (process, dsp):
        command.add_argument("--noise-reduction", action="store_true")
    recording = commands.add_parser("record", help="record from a microphone")
    recording.add_argument("--seconds", type=float, default=30.0)
    recording.add_argument("--device", type=int, help="number from the microphones command")
    commands.add_parser("microphones", help="list microphones")
    for command in (demo, process):
        command.add_argument("--save", action="store_true", help="also save to Supabase")
    commands.add_parser("register", help="create a Supabase account")
    commands.add_parser("check", help="check this computer")
    commands.add_parser("history", help="list saved meetings")
    return parser


def main() -> int:
    """Run the application and show expected errors without a traceback."""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None:  # The windowed .exe has no console.
            stream.reconfigure(encoding="utf-8")
    try:
        args = build_parser().parse_args()
        if args.command is None:
            from gui.main_window import run_app

            return run_app()
        if args.command == "check":
            from scripts.diagnose import main as diagnose

            return diagnose()
        run(args)
    except EXPECTED_ERRORS as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
