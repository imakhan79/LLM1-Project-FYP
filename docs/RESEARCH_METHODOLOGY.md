# Research methodology

No results are included yet. They must come from real, consented recordings.

## Question

Does a keyword dictionary, with context and evidence checks, improve LLM minutes of
Urdu-English meetings?

| Method | Input and instructions |
|---|---|
| A | Whisper transcript, general prompt |
| B | Whisper transcript, structured prompt |
| C | B plus dictionary matches |
| D | C plus keyword context, evidence checks and one revision if there are warnings |

All methods use the same transcript and return the same JSON fields, so A differs from B
in instructions, not output format. D can use one extra request, which adds latency and cost.

## Dataset

1. Get consent from every participant. Cloud consent is separate.
2. `python -m research.experiments template meeting_01`
3. Put one recording in `private/dataset/meeting_01/` and fill in `reference.json`
   by listening. Do not copy the reference from Whisper or the AI.
4. In `keywords`, list the standard name of **every** dictionary term that was spoken.
   A term left out is counted as a false positive.
5. Aim for 20-30 meetings. Mark about 30% as `held_out` before any tuning.
6. `python -m research.experiments validate`

Write words in the same script Whisper should produce. Roman Urdu against Urdu script
counts as errors.

## Run

```bash
python -m research.experiments whisper --models base small medium --snr 20 10 5 0
python -m research.experiments methods --provider claude
python -m research.experiments score reports/research/methods_DATE
```

Before `score`, a person fills in `review_sheet.csv`:

- `human_match`: number of the matching reference item, or `none`
- `human_supported`: does the evidence support the claim? `yes` or `no`
- `human_evidence_correct`: is it the right evidence? `yes` or `no`

Put editing time in `correction_times.csv`. The sheet hides the method names. Do not open
`outputs.json` while reviewing, because it shows them. Results stay **provisional** until
every match is confirmed.

Use `--split held_out --final` once, after all changes are finished. Each use is logged.

## Metrics

- WER = (substitutions + deletions + insertions) / reference words
- Precision = TP / predicted; recall = TP / expected; F1 = 2TP / (predicted + expected)
- Hallucination rate = unsupported claims / reviewed claims
- Evidence accuracy = claims with correct evidence / reviewed claims
- Condition preservation = matched conditions / reference conditions
- Owner and deadline accuracy are measured on matched actions only.

Counts are added over all meetings. Unmeasured values are blank, not zero.

## Limits

- 20-30 meetings is a small sample. Describe differences carefully.
- One reviewer can be biased. A second reviewer on some meetings is better.
- Added white noise is not the same as real room noise.
- A repeated LLM run can give different output.
