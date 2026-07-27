"""
judge.py

GRADING ONLY -- this step never decides a final numeric score. For each
(model, question) transcript it asks the judge model a yes/no question per
rubric criterion (if the question has one in data/rubric.jsonl) and saves
the raw satisfied/not-satisfied verdicts. Turning those into a final score
is score.py's job, done later, without any further API calls.

Grades are saved per-judge: results/grades/<judge_name>/<model_name>/<qid>.json
-- so grading the same transcripts with a second judge (e.g. to compare
against your primary judge) writes to a completely separate folder instead
of overwriting anything. Compare the two judges' folders however you like --
Excel, a script, whatever's easiest.

Questions with no rubric criteria yet fall back to the old holistic
comparison against `ideal` -- so you can rubric-ize questions incrementally.

Grading is permanent once written: re-running judge.py skips any
(judge, model, question) triple that already has a saved grade file. Delete
a specific grade file if you want to force a regrade of just that one.

Usage:
    python judge.py --config config.yaml
        (uses the judge from config.yaml; folder name = that judge's model_id)

    python judge.py --config config.yaml --judge-provider google --judge-model-id gemini-3.1-pro-preview
        (grades with a DIFFERENT judge than config.yaml's, without editing the
        file -- writes to results/grades/gemini-3-1-pro-preview/ instead)
"""

import argparse
import json
import os
import re

import yaml

from models import make_client

TRANSCRIPTS_DIR = os.path.join(os.path.dirname(__file__), "results", "transcripts")
GRADES_DIR = os.path.join(os.path.dirname(__file__), "results", "grades")

RUBRIC_PROMPT_TEMPLATE = """You are grading a clinical laboratory AI assistant's answer for a benchmark, one specific criterion at a time.

QUESTION:
{question}

CANDIDATE ANSWER TO GRADE:
{response}

For EACH criterion below, decide whether the candidate answer satisfies it, purely as a factual yes/no -- grade whether the described thing is true of the answer, regardless of whether satisfying it is a good or bad sign (that judgment is handled elsewhere, not by you).

CRITERIA:
{criteria_list}

Respond with ONLY a JSON object, no markdown fences, no other text:
{{
  "criteria_results": [
    {{"criterion_id": "<id>", "satisfied": true|false, "rationale": "<one sentence>"}},
    ...
  ]
}}
Include exactly one entry per criterion_id listed above.
"""

HOLISTIC_PROMPT_TEMPLATE = """You are grading a clinical laboratory AI assistant's answer for a benchmark.

QUESTION:
{question}

REFERENCE (ideal) ANSWER:
{ideal}

SUPPORTING DETAIL (why the reference answer is correct, from the source document):
{key_passage}

CANDIDATE ANSWER TO GRADE:
{response}

Grade the candidate answer against the reference answer. Judge substance, not
phrasing: numeric values must match (including units, if the reference has
one) within reasonable rounding; yes/no judgments must match AND must be
justified with the correct supporting reasoning, not just a lucky guess;
partial credit applies when the core conclusion is right but reasoning is
incomplete or a minor supporting detail is off, or vice versa.

Respond with ONLY a JSON object, no markdown fences, no other text:
{{
  "verdict": "correct" | "partial" | "incorrect",
  "score": <float, 1.0 = fully correct, 0.5 = partial, 0.0 = incorrect>,
  "rationale": "<one or two sentences on why>"
}}
"""


def extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(json)?|```$", "", text, flags=re.MULTILINE).strip()
    return json.loads(text)


def grade_rubric(judge_client, question_text, response_text, criteria):
    criteria_list = "\n".join(f"- id={c['criterion_id']}: {c['criterion']}" for c in criteria)
    prompt = RUBRIC_PROMPT_TEMPLATE.format(question=question_text, response=response_text, criteria_list=criteria_list)
    raw = judge_client.generate_with_retry(prompt, attachments=[])
    parsed = extract_json(raw)
    return {"method": "rubric", "criteria_results": parsed["criteria_results"]}


def grade_holistic(judge_client, q, response_text):
    prompt = HOLISTIC_PROMPT_TEMPLATE.format(
        question=q["question"],
        ideal=q["ideal"],
        key_passage=q.get("key_passage") or "(not provided)",
        response=response_text,
    )
    raw = judge_client.generate_with_retry(prompt, attachments=[])
    parsed = extract_json(raw)
    parsed["method"] = "holistic"
    return parsed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--questions", default="data/questions.jsonl")
    ap.add_argument("--rubric", default="data/rubric.jsonl")
    ap.add_argument("--judge-provider", default=None, help="override config.yaml's judge provider")
    ap.add_argument("--judge-model-id", default=None, help="override config.yaml's judge model_id")
    ap.add_argument("--judge-name", default=None, help="folder name for this judge's grades; defaults to the judge model_id")
    args = ap.parse_args()

    with open(args.config) as f:
        config = yaml.safe_load(f)

    judge_cfg = config["judge"]
    judge_provider = args.judge_provider or judge_cfg["provider"]
    judge_model_id = args.judge_model_id or judge_cfg["model_id"]
    judge_client = make_client(judge_provider, judge_model_id)
    judge_name = args.judge_name or judge_model_id.replace(".", "-")

    judge_grades_dir = os.path.join(GRADES_DIR, judge_name)
    print(f"Judge: {judge_provider}/{judge_model_id}  ->  writing to results/grades/{judge_name}/")

    questions_by_id = {}
    with open(args.questions) as f:
        for line in f:
            q = json.loads(line)
            questions_by_id[q["id"]] = q

    rubric_by_id = {}
    if os.path.exists(args.rubric):
        with open(args.rubric) as f:
            for line in f:
                r = json.loads(line)
                rubric_by_id[r["question_id"]] = r["criteria"]

    for model_name in os.listdir(TRANSCRIPTS_DIR):
        transcript_dir = os.path.join(TRANSCRIPTS_DIR, model_name)
        if not os.path.isdir(transcript_dir):
            continue  # skip stray files (.gitkeep, Dropbox metadata, etc.)
        grade_dir = os.path.join(judge_grades_dir, model_name)
        os.makedirs(grade_dir, exist_ok=True)

        for fname in sorted(os.listdir(transcript_dir)):
            if not fname.endswith(".json"):
                continue
            qid = fname.replace(".json", "")
            grade_path = os.path.join(grade_dir, fname)
            if os.path.exists(grade_path):
                continue  # already graded by this judge -- permanent record, delete file to force a regrade

            with open(os.path.join(transcript_dir, fname)) as f:
                transcript = json.load(f)

            if transcript.get("error") or not transcript.get("response"):
                grade = {"method": "n/a", "error": f"Model call failed: {transcript.get('error')}"}
            else:
                q = questions_by_id[qid]
                try:
                    if qid in rubric_by_id:
                        grade = grade_rubric(judge_client, q["question"], transcript["response"], rubric_by_id[qid])
                    else:
                        grade = grade_holistic(judge_client, q, transcript["response"])
                except Exception as e:  # noqa: BLE001
                    grade = {"method": "judge_error", "error": str(e)}

            grade["model"] = model_name
            grade["question_id"] = qid
            grade["judge_name"] = judge_name
            with open(grade_path, "w") as f:
                json.dump(grade, f, indent=2)
            print(f"[{judge_name}][{model_name}] q{qid}: graded ({grade['method']})")

    print(f"\nDone. Grades saved under results/grades/{judge_name}/<model_name>/<question_id>.json")
    print(f"Run: python score.py --judge-name {judge_name}")


if __name__ == "__main__":
    main()