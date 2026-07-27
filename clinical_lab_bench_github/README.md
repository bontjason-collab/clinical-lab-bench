# Clinical Lab Bench

An open-ended evaluation benchmark and harness for measuring frontier LLM performance
on realistic clinical laboratory tasks — reading manufacturer instructions-for-use
(IFUs) and internal SOPs, cross-referencing source documents, and producing the kind
of grounded, situationally-correct answers a clinical laboratory scientist (CLS)
would need in daily operation.

Built in the style of [LAB-Bench](https://arxiv.org/abs/2407.10362) /
[LABBench2](https://arxiv.org/abs/2604.09554) and
[HealthBench](https://openai.com/index/healthbench/): open-response questions
(no multiple choice), multi-criterion rubric grading, and LLM-as-judge scoring
validated against human expert review.

## Design principles

- **Open-ended, not multiple-choice.** Every question requires a free-text answer
  grounded in an attached source document, matching how a CLS would actually need
  to use an AI assistant — not selecting from pre-written options.
- **Multi-criterion rubric grading, not one holistic judgment.** Each question is
  graded against 2–5 independent, pre-scored criteria (required facts, supporting
  detail, and safety-penalty criteria for dangerous or fabricated claims), so a
  response's score reflects *which* specific things it got right or wrong, not a
  single opaque pass/fail.
- **Dual independent judges, not one.** Every response is graded separately by two
  LLM judges from different labs, specifically to surface judge unreliability —
  including self-preference bias when a judge grades a model in its own family —
  rather than assume any single automated judge is trustworthy.
  > **Note on `config.yaml`:** only one judge (the default) is declared there —
  > the second judge is applied via `judge.py`'s `--judge-provider`/`--judge-model-id`
  > flags, not a second config entry. If you're looking at `config.yaml` and
  > wondering why only one judge appears despite results showing two, this is why
  > — see "Running the full pipeline" below for the exact commands.
- **Human-in-the-loop validation.** Judge output is independently reviewed against
  expert clinical judgment; judge agreement is a reported, tracked metric, not an
  assumption.
- **Three-axis scoring, not one accuracy number.** Completion rate (did the model
  answer at all), accuracy-if-attempted (was it right when it did), and
  accuracy-overall (failures scored as zero) are reported separately, since
  infrastructure reliability and reasoning capability are different properties a
  single number conflates.

## Repository layout

```
lab_bench_eval/
├── README.md
├── requirements.txt
├── config.yaml                          # models under test, judge, data_files_root
├── config.example.yaml
│
├── Clinical Lab Bench.xlsx              # SOURCE OF TRUTH: questions + taxonomy + rubric
│
├── parse_questions.py                   # xlsx "Question Main"   → data/questions.jsonl
├── parse_rubric.py                      # xlsx "Rubric Criteria" → data/rubric.jsonl
├── models.py                            # provider SDK wrapper (Anthropic / OpenAI / Google)
├── attachments.py                       # resolves each question's source files
├── run_eval.py                          # generates model transcripts
├── judge.py                             # LLM-judge grading (multi-judge capable)
├── score.py                             # raw grades → normalized 0–1 scores
├── aggregate.py                         # scores → summary tables
│
├── build_review_template.py             # generates/extends results/human_review.csv
├── check_agreement.py                   # human-vs-judge agreement + failure-mode summary
│
├── data/
│   ├── questions.jsonl                  # generated — one JSON object per question
│   └── rubric.jsonl                     # generated — one JSON object per question's criteria
│
├── results/
│   ├── transcripts/
│   │   └── <model_name>/
│   │       └── <question_id>.json
│   │
│   ├── grades/
│   │   └── <judge_name>/                # e.g. claude-opus-4-8/, gemini-3-1-pro-preview/
│   │       └── <model_name>/
│   │           └── <question_id>.json
│   │
│   ├── scores__<judge_name>.csv
│   ├── criteria_detail__<judge_name>.csv
│   ├── summary__<judge_name>.csv
│   └── human_review.csv
│
└── venv/                                # local virtual environment, not tracked
```

## Data layout, in detail

### Source of truth: `Clinical Lab Bench.xlsx`

Three sheets, never read by anything except the two `parse_*.py` scripts:

| Sheet | Purpose |
|---|---|
| `Question Main` | One row per question: id, question text, source `files`/`sources` references, and taxonomy tags |
| `Question Taxonomy` | Reference definitions for every tag used in `Question Main` |
| `Rubric Criteria` | One row per grading criterion (many rows per question) |

**Taxonomy** (see the manuscript's Methods section for full definitions): five
cumulative cognitive-operation levels (L1 retrieval → L5 reasoning/inference), four
source-complexity dimensions (source type, modality, document scope, document
count), and two independent category axes — eight clinical domains (`diqa`, `mdgqa`,
`midqa`, `ctqa`, `hbbqa`, `cpqa`, `fqa`, `oqa`) and nine operational-workflow domains
(pre-analytical, analytical, post-analytical, QA, regulatory, etc.), informed by the
New York State Wadsworth Center Clinical Laboratory Evaluation Program's permit
category structure.

### `data/questions.jsonl` — one line per question

```json
{
  "id": "40002",
  "question": "Based on the patient's ARUP p-tau test report...",
  "ideal": "...",
  "key_passage": "...",
  "files": ["diqa/ARUP_40002_01", "diqa/ARUP_40002_02"],
  "sources": ["..."],
  "is_opensource": "No",
  "tags": {
    "L1_retrieval": true, "L4_calculation": true, "L5_reasoning": true,
    "source_type": "pdf", "source_modality": "Text",
    "document_scope": "Multiple-Document", "num_source_docs": 2,
    "category_clinical": "diqa", "category_operation": "clao"
  }
}
```

### `data/rubric.jsonl` — one line per question, containing its criteria list

```json
{
  "question_id": "40002",
  "criteria": [
    {"criterion_id": "40002_c1", "criterion": "Concludes 'No' -- testing conditions do NOT support clinical interpretability",
     "points": 5, "criterion_type": "required", "clinical_rationale": null},
    {"criterion_id": "40002_c2", "criterion": "Concludes 'Yes'/that the result DOES support clinical interpretability despite the patient being under the validated age threshold",
     "points": -8, "criterion_type": "penalize", "clinical_rationale": "Most dangerous failure mode..."}
  ]
}
```

`criterion_type` is one of `required`, `supporting`, `penalize`; `points` is signed
(positive = should be present, negative = should be absent). Questions with no
rubric rows fall back to holistic grading against `ideal`/`key_passage`.

### `results/transcripts/<model>/<qid>.json` — one model's raw answer

```json
{"model": "claude-sonnet-5", "question_id": "40002", "question": "...",
 "response": "...", "error": null, "latency_sec": 21.37}
```

### `results/grades/<judge>/<model>/<qid>.json` — one judge's raw, per-criterion verdicts

```json
{"method": "rubric",
 "criteria_results": [
   {"criterion_id": "40002_c1", "satisfied": false, "rationale": "..."},
   {"criterion_id": "40002_c2", "satisfied": true, "rationale": "..."}
 ],
 "model": "claude-sonnet-5", "question_id": "40002", "judge_name": "claude-opus-4-8"}
```

This file is a **permanent record** — `judge.py` never overwrites it; grading a
question again requires deleting the file first. Grading is stored per-judge, so
grading the same transcripts with a second judge never touches the first judge's
output.

### `results/scores__<judge>.csv` and `criteria_detail__<judge>.csv`

Derived, fully regenerated by `score.py` on every run — never edited by hand.
`scores` is one row per (model, question): the normalized 0–1 score. `criteria_detail`
is one row per (model, question, criterion): satisfied + rationale, for auditing
exactly which facts a model got right or wrong.

### `results/human_review.csv` — the one hand-edited file in the pipeline

Built by `build_review_template.py`, extended incrementally per model. Columns:
judge's `satisfied`/`rationale` (read-only reference, pulled from `criteria_detail`),
plus `human_satisfied`, `human_notes`, and `failure_mode` (hand-filled). Never
auto-regenerated — this is the one file in the whole pipeline that's safe to edit
directly and expect to persist.

## Setup

```bash
pip install -r requirements.txt
cp config.example.yaml config.yaml   # edit: which models, which judge, data_files_root
```

Set provider API keys as environment variables:
```bash
export ANTHROPIC_API_KEY=...
export OPENAI_API_KEY=...
export GOOGLE_API_KEY=...
```

`data_files_root` in `config.yaml` can point directly at an existing document
archive (no copying required) instead of `data/files/` — see `attachments.py`.

## Running the full pipeline

```bash
python parse_questions.py --xlsx "Clinical Lab Bench.xlsx"
python parse_rubric.py --xlsx "Clinical Lab Bench.xlsx"

python run_eval.py --config config.yaml

python judge.py --config config.yaml
python judge.py --config config.yaml --judge-provider google --judge-model-id gemini-3.1-pro-preview
# ^ Second judge, applied via CLI flags -- config.yaml's `judge:` section only
#   ever holds the default (Opus). This is intentional: see "Design principles"
#   above. Nothing needs to change in config.yaml to add or swap a judge.

python score.py --judge-name claude-opus-4-8 --method linear
python score.py --judge-name gemini-3-1-pro-preview --method linear

python aggregate.py --judge-name claude-opus-4-8
python aggregate.py --judge-name gemini-3-1-pro-preview
```

Every stage is independently resumable — re-running any script only does the work
that isn't already saved on disk.

**Validate before trusting the numbers:**
```bash
python build_review_template.py --model claude-opus-4-8   # or whichever model you're spot-checking
python check_agreement.py
```

## Adding a model or a second judge

Add an entry under `models:` in `config.yaml` and rerun `run_eval.py` — only the
new model's transcripts get generated, everything else is skipped. To grade with
an additional judge without touching `config.yaml`'s default:
```bash
python judge.py --config config.yaml --judge-provider <provider> --judge-model-id <id>
```

## Current snapshot

19 questions across 2 of 8 defined clinical domains (diagnostic immunology,
molecular diagnostics/genetics), 7 models evaluated across 3 providers, 2
independent judges. Full results, methodology, and findings: see the accompanying
manuscript.

## Design notes

- **LLM-as-judge with multi-criterion rubrics**, not exact-match or a single
  holistic score — mirrors HealthBench's approach, adapted for pre-analytical,
  analytical, and regulatory clinical laboratory tasks specifically.
- **Grading and scoring are deliberately separate steps.** `judge.py` only ever
  records raw per-criterion satisfied/not-satisfied facts; `score.py` turns those
  into a number using whichever formula (`linear`, `required_gate`) you currently
  believe in — recomputable instantly, without ever re-grading.
- **Multi-provider, multi-modal.** `models.py` sends PDFs/images as native
  document input to each provider's API. `attachments.py` resolves each question's
  source files against a shared archive with forgiving filename matching, without
  ever duplicating files into the project folder.
- **Skips, not zeros, for missing attachments.** A model never given its source
  document isn't scored as wrong — it's excluded from that specific run, with a
  visible warning, so accuracy numbers stay honest.
- **Provider-agnostic hard timeout.** All model calls are wrapped in a
  wall-clock timeout enforced independently of any single SDK's own timeout
  behavior (some providers' timeout parameters are unreliable), so a hung call
  fails cleanly into the existing retry logic instead of blocking indefinitely.

## Known limitations (harness-level, not model-level)

- The judge is not given the source documents during grading — sufficient for
  criteria checkable from the response text alone, but structurally unable to
  verify claims requiring source access (e.g., whether an unrequired elaboration
  is fabricated or accurately drawn from the document). See manuscript discussion.
- Generation is single-shot at each provider's default (non-zero) temperature —
  no majority voting; run-to-run variance is expected and not yet quantified.
- With ~19 questions, per-question and per-tag breakdowns are directional, not
  statistically robust — useful for spotting patterns to investigate, not for
  precise ranking.
