"""Run and score the FYP experiments.

    python -m research.experiments template meeting_01
    python -m research.experiments validate
    python -m research.experiments whisper --models base small medium --snr 20 10 5
    python -m research.experiments methods --provider claude
    python -m research.experiments score reports/research/methods_...

Results come only from recordings in the dataset. See docs/RESEARCH_METHODOLOGY.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

import soundfile

from ai.prompts import GENERAL_PROMPT, SYSTEM_PROMPT, build_revision_prompt
from ai.providers import ProviderError, SummaryProvider, create_provider
from ai.schemas import MeetingSummary
from ai.summarizer import Summarizer
from ai.verifier import EvidenceVerifier
from audio.converter import ConversionError, convert_to_wav
from audio.preprocessing import add_noise
from config.settings import PRIVATE_DIR, REPORTS_DIR, SettingsError, load_settings
from dictionary.matcher import DictionaryError, Keyword, KeywordMatcher, load_dictionary
from research.evaluation import (
    EvaluationError, MethodOutput, Reference, Sample, Scorer, load_dataset, load_reviews,
    write_csv, write_review_sheets, write_template,
)
from research.graphs import bar_chart, line_chart
from research.metrics import Metrics, Ratio, combine, keyword_metrics, word_error_rate
from speech.timestamps import Segment
from speech.transcriber import Transcriber, TranscriptionError

METHODS = {
    "A": "Whisper + general prompt",
    "B": "Whisper + structured prompt",
    "C": "Whisper + structured prompt + dictionary",
    "D": "Whisper + dictionary + context + evidence verification",
}
NOTE = "Not measured values are blank. They are not zero."


def summarize_with_method(
    method: str, provider: SummaryProvider, segments: Sequence[Segment],
    keywords: Sequence[Keyword], threshold: float,
) -> MeetingSummary:
    """Create minutes with one of the four compared methods.

    All methods return the same JSON fields, because results could not be scored
    consistently otherwise. Method A therefore differs from B in its instructions,
    not in its output format. Method D makes one extra request if the verifier
    raises warnings.
    """
    if method not in METHODS:
        raise ValueError(f"Unknown method: {method}")
    matches = KeywordMatcher(keywords, threshold).match(segments) if method in "CD" else []
    minutes = Summarizer(
        provider, system=GENERAL_PROMPT if method == "A" else SYSTEM_PROMPT,
        use_context=method == "D",
    ).summarize(segments, matches, cloud_consent=True)  # Checked before the run starts.
    if method == "D":
        report = EvidenceVerifier(segments, keywords).verify(minutes)
        warnings = [f"{c.claim_type} '{c.text}': {w}" for c in report.claims for w in c.warnings]
        warnings += report.omissions
        if warnings:
            minutes = provider.generate(
                build_revision_prompt(minutes, warnings, segments), SYSTEM_PROMPT)
    return minutes


def _new_folder(root: Path, name: str) -> Path:
    folder = root / f"{name}_{datetime.now():%Y%m%d_%H%M%S_%f}"
    folder.mkdir(parents=True)
    return folder


def _dump(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _dictionary_hash(keywords: Sequence[Keyword]) -> str:
    text = json.dumps([asdict(k) for k in keywords], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def run_methods(
    samples: Sequence[Sample], provider: SummaryProvider, transcriber: Transcriber,
    keywords: Sequence[Keyword], threshold: float, language: str | None, root: Path,
    say: Callable[[str], None] = print,
) -> Path:
    """Run methods A-D on identical transcripts and write blind review sheets."""
    if provider.name == "demo":
        raise EvaluationError("Demo output is not AI output and cannot be evaluated.")
    if provider.is_cloud:
        missing = [s.reference.meeting_id for s in samples
                   if not s.reference.cloud_processing_consent]
        if missing:
            raise EvaluationError(
                "No consent for cloud processing: " + ", ".join(missing))
    folder = _new_folder(root, "methods")
    outputs: list[MethodOutput] = []
    failures: list[dict[str, str]] = []
    references = {s.reference.meeting_id: s.reference for s in samples}
    _dump(folder / "references.json", [r.model_dump() for r in references.values()])
    _dump(folder / "settings.json", {
        "provider": provider.name, "model": provider.model,
        "whisper_model": transcriber.model_size, "device": transcriber.device,
        "language": language or "detected", "fuzzy_threshold": threshold,
        "dictionary_sha256": _dictionary_hash(keywords), "methods": METHODS,
        "system_prompt": SYSTEM_PROMPT, "general_prompt": GENERAL_PROMPT,
        "split": samples[0].reference.split, "started": datetime.now().isoformat(),
    })
    order = random.Random(0)
    for number, sample in enumerate(samples, 1):
        reference = sample.reference
        say(f"[{number}/{len(samples)}] {reference.meeting_id}: transcribing")
        wav = convert_to_wav(sample.audio, folder / "work" / f"{reference.meeting_id}.wav")
        started = time.perf_counter()
        segments = transcriber.transcribe(wav, language)
        transcription_seconds = time.perf_counter() - started
        audio_seconds = soundfile.info(wav).duration
        wav.unlink()
        if not segments:
            failures.append({"meeting_id": reference.meeting_id, "method": "all",
                             "error": "no speech detected"})
            continue
        # A random order stops one method from always benefiting from a warm cache.
        for method in order.sample(list(METHODS), len(METHODS)):
            say(f"    method {method}")
            started = time.perf_counter()
            try:
                minutes = summarize_with_method(method, provider, segments, keywords, threshold)
            except ProviderError as error:
                failures.append({"meeting_id": reference.meeting_id, "method": method,
                                 "error": str(error)})
                continue
            identity = f"{folder.name}/{reference.meeting_id}/{method}"
            outputs.append(MethodOutput(
                output_id=hashlib.sha256(identity.encode()).hexdigest()[:10],
                meeting_id=reference.meeting_id, method=method,
                environment=reference.environment,
                microphone_distance_m=reference.microphone_distance_m,
                latency_seconds=transcription_seconds + time.perf_counter() - started,
                audio_seconds=audio_seconds, segments=segments, minutes=minutes))
            # Save after every request, so a later failure loses nothing.
            _dump(folder / "outputs.json", [o.model_dump() for o in outputs])
    _dump(folder / "failures.json", failures)
    if not outputs:
        reason = failures[0]["error"] if failures else "no output"
        raise EvaluationError(f"Every request failed. First error: {reason}")
    write_review_sheets(outputs, references, folder)
    return folder


def _format(ratio: Ratio | None) -> str:
    return "" if ratio is None or ratio.value is None else f"{ratio.value:.4f}"


def _table(rows: Mapping[str, Metrics], first: str) -> tuple[list[str], list[list[str]]]:
    names = list(dict.fromkeys(name for metrics in rows.values() for name in metrics))
    return [first, *names], [
        [label, *(_format(metrics.get(n)) for n in names)] for label, metrics in rows.items()]


def _markdown(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """Write one metric per line, which stays readable with many metrics."""
    lines = ["| Metric | " + " | ".join(row[0] for row in rows) + " |",
             "|---|" + "---|" * len(rows)]
    lines += [f"| {name} | " + " | ".join(row[i] or "not measured" for row in rows) + " |"
              for i, name in enumerate(header) if i]
    return "\n".join(lines)


def score_methods(folder: Path, keywords: Sequence[Keyword], threshold: float = 86.0) -> Path:
    """Score a methods run, using every review answer that has been filled in."""
    try:
        outputs = [MethodOutput.model_validate(o) for o in
                   json.loads((folder / "outputs.json").read_text(encoding="utf-8"))]
        references = {r["meeting_id"]: Reference.model_validate(r) for r in
                      json.loads((folder / "references.json").read_text(encoding="utf-8"))}
        settings = json.loads((folder / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError) as error:
        raise EvaluationError(f"{folder} is not a valid methods run.") from error
    if settings["dictionary_sha256"] != _dictionary_hash(keywords):
        raise EvaluationError("The keyword dictionary changed after this run. Score with the "
                              "same dictionary, or run the methods again.")
    reviews, times = load_reviews(folder)
    done: dict[str, set[str]] = {}
    for output in outputs:
        done.setdefault(output.meeting_id, set()).add(output.method)
    complete = {meeting for meeting, methods in done.items() if methods == set(METHODS)}
    excluded = sorted(references.keys() - complete)
    if not complete:
        raise EvaluationError("No meeting has results for all four methods.")

    scorer = Scorer(keywords, threshold)
    scored = [(o, scorer.score(o, references[o.meeting_id], reviews, times.get(o.output_id)))
              for o in outputs if o.meeting_id in complete]
    scored.sort(key=lambda item: (item[0].meeting_id, item[0].method))
    header, rows = _table({str(i): m for i, (_, m) in enumerate(scored)}, "row")
    write_csv(folder / "per_meeting.csv",
              ["meeting_id", "method", "environment", "distance_m", *header[1:]],
              [[o.meeting_id, o.method, o.environment, o.microphone_distance_m, *row[1:]]
               for (o, _), row in zip(scored, rows)])
    by_method = {method: combine(m for o, m in scored if o.method == method)
                 for method in METHODS}
    header, rows = _table(by_method, "method")
    write_csv(folder / "summary.csv", header, rows)
    groups = {
        f"{o.method} | {label}": None for o, _ in scored
        for label in (o.environment, f"{o.microphone_distance_m:g} m")}
    grouped = {key: combine(
        m for o, m in scored
        if key in (f"{o.method} | {o.environment}", f"{o.method} | {o.microphone_distance_m:g} m")
    ) for key in sorted(groups)}
    write_csv(folder / "by_condition.csv", *_table(grouped, "method_and_condition"))

    values = {f"Method {m}": {n: r.value for n, r in metrics.items()}
              for m, metrics in by_method.items()}
    confirmed = combine(m for _, m in scored)["human_confirmed_matches"].value or 0.0
    status = "" if confirmed == 1 else " (PROVISIONAL)"
    charts = [
        bar_chart(folder / "accuracy.png", f"Accuracy by method{status}", values,
                  ["keyword_f1", "decision_precision", "decision_recall", "action_f1",
                   "owner_accuracy", "deadline_accuracy", "condition_preservation_rate"],
                  "Score"),
        bar_chart(folder / "reliability.png", f"Evidence and hallucination{status}", values,
                  ["hallucination_rate", "evidence_accuracy"], "Share of reviewed claims"),
        bar_chart(folder / "latency.png", "Mean processing latency", values,
                  ["latency_seconds"], "Seconds", percent=False),
    ]
    notes = [f"- Meetings compared: {len(complete)} ({settings['split']} split)",
             f"- Model: {settings['provider']} {settings['model']}; "
             f"Whisper {settings['whisper_model']}",
             f"- Claim matches confirmed by a person: {confirmed:.0%}"]
    if confirmed < 1:
        notes.append("- **Provisional:** unconfirmed matches are automatic text-similarity "
                     "suggestions. Do not report them as final results.")
    if excluded:
        notes.append(f"- Excluded because a method failed: {', '.join(excluded)}")
    if len(complete) < 20:
        notes.append("- Fewer than 20 meetings: differences may be due to chance.")
    _write_report(folder, "Comparison of methods A-D", notes + [
        f"- Method {m}: {text}" for m, text in METHODS.items()] + [
        "- Dictionary effect: compare B with C. Context and verification effect: compare C "
        "with D."], _markdown(header, rows), charts)
    return folder


def _write_report(
    folder: Path, title: str, notes: Iterable[str], table: str, charts: Iterable[Path | None]
) -> None:
    images = "\n\n".join(f"![{c.stem}]({c.name})" for c in charts if c)
    notes_text = "\n".join(notes)
    (folder / "report.md").write_text(
        f"# {title}\n\n{notes_text}\n- {NOTE}\n\n{table}\n\n{images}\n", encoding="utf-8")


def run_whisper(
    samples: Sequence[Sample], models: Sequence[str], snrs: Sequence[float], device: str,
    language: str | None, keywords: Sequence[Keyword], threshold: float, root: Path,
    make: Callable[[str, str], Transcriber] = Transcriber,
    say: Callable[[str], None] = print,
) -> Path:
    """Compare Whisper sizes, recording conditions and controlled added noise."""
    folder = _new_folder(root, "whisper")
    scorer = Scorer(keywords, threshold)
    wavs = {s.reference.meeting_id: convert_to_wav(
        s.audio, folder / "work" / f"{s.reference.meeting_id}.wav") for s in samples}
    variants: list[tuple[str, float | None, Path, Reference]] = []
    for sample in samples:
        reference, wav = sample.reference, wavs[sample.reference.meeting_id]
        variants.append(("as recorded", None, wav, reference))
        for snr in snrs:
            audio, rate = soundfile.read(wav, dtype="float64")
            if not audio.any():
                raise EvaluationError(f"{reference.meeting_id}: the recording is silent.")
            noisy = add_noise(audio, snr)
            # Scale instead of clipping, which would add a second kind of distortion.
            peak = max(1.0, float(abs(noisy).max()) / 0.99)
            path = wav.with_name(f"{wav.stem}_snr{snr:g}.wav")
            soundfile.write(path, noisy / peak, rate, subtype="PCM_16")
            variants.append((f"added noise {snr:g} dB", snr, path, reference))
    results: list[tuple[str, str, float | None, Reference, Metrics, str]] = []
    for model in models:
        transcriber = make(model, device)
        for label, snr, path, reference in variants:
            say(f"{model}: {reference.meeting_id}, {label}")
            started = time.perf_counter()
            segments = transcriber.transcribe(path, language)
            seconds = time.perf_counter() - started
            text = " ".join(s.text for s in segments)
            metrics = {"word_error_rate": word_error_rate(reference.transcript, text)}
            metrics |= keyword_metrics(
                reference.keywords, scorer.found_keywords(s.text for s in segments))
            metrics["real_time_factor"] = Ratio(seconds, soundfile.info(path).duration)
            results.append((model, label, snr, reference, metrics, text))
    for _, _, path, _ in variants:
        path.unlink()

    header, rows = _table({str(i): r[4] for i, r in enumerate(results)}, "row")
    write_csv(folder / "per_recording.csv",
              ["model", "audio", "meeting_id", "environment", "distance_m", *header[1:],
               "transcript"],
              [[m, label, ref.meeting_id, ref.environment, ref.microphone_distance_m,
                *row[1:], text]
               for (m, label, _, ref, _, text), row in zip(results, rows)])

    def select(test) -> Metrics:
        return combine(r[4] for r in results if test(r))

    summary = {m: select(lambda r: r[0] == m and r[2] is None) for m in models}
    header, rows = _table(summary, "model")
    write_csv(folder / "summary.csv", header, rows)
    grouped: dict[str, Metrics] = {}
    noise_lines: dict[str, list] = {}
    distance_lines: dict[str, list] = {}
    for model in models:
        for environment in ("quiet", "noisy"):
            grouped[f"{model} | {environment}"] = select(
                lambda r: r[0] == model and r[2] is None and r[3].environment == environment)
        for distance in sorted({s.reference.microphone_distance_m for s in samples}):
            metrics = select(lambda r: r[0] == model and r[2] is None
                             and r[3].microphone_distance_m == distance)
            grouped[f"{model} | {distance:g} m"] = metrics
            distance_lines.setdefault(model, []).append(
                (distance, metrics["word_error_rate"].value))
        for snr in snrs:
            metrics = select(lambda r: r[0] == model and r[2] == snr)
            grouped[f"{model} | added noise {snr:g} dB"] = metrics
            noise_lines.setdefault(model, []).append((snr, metrics["word_error_rate"].value))
    grouped = {key: metrics for key, metrics in grouped.items() if metrics}
    write_csv(folder / "by_condition.csv", *_table(grouped, "model_and_condition"))
    values = {m: {n: r.value for n, r in metrics.items()} for m, metrics in summary.items()}
    environments = {
        m: {e: grouped[f"{m} | {e}"]["word_error_rate"].value
            for e in ("quiet", "noisy") if f"{m} | {e}" in grouped} for m in models}
    charts = [
        bar_chart(folder / "models.png", "Whisper model comparison", values,
                  ["word_error_rate", "keyword_precision", "keyword_recall", "keyword_f1"],
                  "Score"),
        bar_chart(folder / "environments.png", "Word error rate by environment", environments,
                  ["quiet", "noisy"], "Word error rate (lower is better)"),
        line_chart(folder / "noise.png", "Effect of controlled white noise", noise_lines,
                   "Signal-to-noise ratio (dB)", "Word error rate"),
        line_chart(folder / "distance.png", "Effect of microphone distance", distance_lines,
                   "Distance (m)", "Word error rate"),
    ]
    _write_report(folder, "Speech recognition results", [
        f"- Recordings: {len(samples)} ({samples[0].reference.split} split)",
        "- The table uses the audio as recorded, without added noise.",
        "- SNR is relative to the recording, which already contains some noise.",
    ], _markdown(header, rows), charts)
    return folder


def _check_final(args: argparse.Namespace, root: Path) -> None:
    """Keep a record of every use of the held-out data."""
    if args.split != "held_out":
        return
    if not args.final:
        raise EvaluationError("Held-out data is for the final evaluation only. Finish all "
                              "changes on development data, then add --final.")
    root.mkdir(parents=True, exist_ok=True)
    with open(root / "held_out_runs.log", "a", encoding="utf-8") as file:
        file.write(f"{datetime.now().isoformat()} {args.command}\n")


def build_parser() -> argparse.ArgumentParser:
    """Define the command-line interface."""
    parser = argparse.ArgumentParser(description="MeetMind AI research experiments")
    parser.add_argument("--dataset", type=Path, default=PRIVATE_DIR / "dataset")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("template", help="create a blank reference").add_argument("meeting_id")
    commands.add_parser("validate", help="check the dataset")
    commands.add_parser("score", help="score a methods run").add_argument("folder", type=Path)
    methods = commands.add_parser("methods", help="compare methods A-D")
    methods.add_argument("--provider", choices=("claude", "ollama"), default="claude")
    methods.add_argument("--whisper-model", choices=("base", "small", "medium"), default="small")
    whisper = commands.add_parser("whisper", help="compare speech recognition")
    whisper.add_argument("--models", nargs="+", choices=("base", "small", "medium"),
                         default=["base", "small", "medium"])
    whisper.add_argument("--snr", nargs="*", type=float, default=[])
    for command in (methods, whisper):
        command.add_argument("--split", choices=("development", "held_out"),
                             default="development")
        command.add_argument("--final", action="store_true")
        command.add_argument("--language", choices=("ur", "en"))
    return parser


def active_dictionary() -> list[Keyword]:
    """Use the dictionary edited in the app, or the default one."""
    path = PRIVATE_DIR / "keywords.json"
    return load_dictionary(path) if path.exists() else load_dictionary()


def run(args: argparse.Namespace) -> None:
    """Execute a command."""
    root = REPORTS_DIR / "research"
    if args.command == "template":
        name = args.meeting_id
        if not name.replace("_", "").replace("-", "").isalnum() or not name.isascii():
            raise EvaluationError("Use only letters, digits, - and _ in the meeting id.")
        print(f"Fill in {write_template(args.dataset / name)}")
        print("Then put the recording in the same folder.")
        return
    if args.command == "validate":
        total = 0
        for split in ("development", "held_out"):
            try:
                count = len(load_dataset(args.dataset, split))
            except EvaluationError as error:
                if "Fix the dataset" in str(error):
                    raise
                count = 0
            total += count
            print(f"{split}: {count} meetings")
        print("Target: 20-30 meetings in total." if total < 20 else "Dataset size is on target.")
        return
    keywords = active_dictionary()
    if args.command == "score":
        print(f"Results: {score_methods(args.folder, keywords) / 'report.md'}")
        return
    settings = load_settings()
    samples = load_dataset(args.dataset, args.split)
    if args.command == "whisper":
        _check_final(args, root)
        folder = run_whisper(samples, list(dict.fromkeys(args.models)),
                             list(dict.fromkeys(args.snr)), settings.whisper_device,
                             args.language, keywords, 86.0, root)
        print(f"Results: {folder / 'report.md'}")
        return
    provider = create_provider(args.provider, settings)
    requests = f"at least {len(samples) * len(METHODS)} requests"
    if provider.is_cloud and input(
        f"Send {len(samples)} transcripts to {provider.name} ({requests}, billed to your "
        "account)? [yes/no]: ").strip().lower() not in {"y", "yes"}:
        raise EvaluationError("Cancelled. Nothing was sent.")
    _check_final(args, root)
    folder = run_methods(samples, provider,
                         Transcriber(args.whisper_model, settings.whisper_device),
                         keywords, 86.0, args.language, root)
    print(f"Fill in review_sheet.csv and correction_times.csv in {folder}")
    print(f'Then run: python -m research.experiments score "{folder.as_posix()}"')


def main() -> int:
    """Run the command and show expected errors without a traceback."""
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    try:
        run(build_parser().parse_args())
    except (EvaluationError, ProviderError, ConversionError, TranscriptionError,
            DictionaryError, SettingsError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
