"""
score.py

SCORING ONLY -- no API calls, instant, rerun as often as you like. Reads the
raw per-criterion grades judge.py already saved FOR ONE JUDGE, plus the
rubric's point values, and computes a final 0-1 score per (model, question)
using whichever method you pick.

Reads from results/grades/<judge_name>/ and writes
results/scores__<judge_name>.csv and results/criteria_detail__<judge_name>.csv
-- so scoring two different judges' grades never overwrites each other.
Open both CSVs side by side (Excel, a pivot table, VLOOKUP on
model+question_id+criterion_id, whatever you like) to compare judges
directly.

Usage:
    python score.py --judge-name claude-opus-4-8 --method linear
    python score.py --judge-name gemini-3-1-pro-preview --method linear
"""

import argparse
import json
import os

import pandas as pd

RUBRIC_PATH = os.path.join(os.path.dirname(__file__), "data", "rubric.jsonl")


# ---- Scoring methods -------------------------------------------------------
# Each takes (criteria: list of rubric criterion dicts, satisfied: dict of
# criterion_id -> bool) and returns a float in [0, 1], or None if unscorable.

def score_linear(criteria, satisfied):
    """Sum of points for satisfied criteria (negative points subtract),
    divided by the max possible (sum of positive points). No hard rules."""
    max_possible = sum(c["points"] for c in criteria if c["points"] > 0)
    if max_possible <= 0:
        return None
    earned = sum(c["points"] for c in criteria if satisfied.get(c["criterion_id"], False))
    return max(0.0, min(1.0, earned / max_possible))


def score_required_gate(criteria, satisfied, cap=0.5):
    """Same as linear, but if ANY 'required' criterion is unsatisfied, the
    score is capped -- reflects "got some things right but missed something
    that must be right" being worse than a linear sum implies."""
    linear = score_linear(criteria, satisfied)
    if linear is None:
        return None
    required = [c for c in criteria if c["criterion_type"] == "required"]
    required_met = all(satisfied.get(c["criterion_id"], False) for c in required)
    return linear if required_met else min(linear, cap)


METHODS = {
    "linear": score_linear,
    "required_gate": score_required_gate,
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge-name", required=True, help="which judge's grades to score, matching the folder under results/grades/")
    ap.add_argument("--method", default="linear", choices=list(METHODS.keys()))
    ap.add_argument("--cap", type=float, default=0.5, help="only used by required_gate")
    args = ap.parse_args()

    grades_dir = os.path.join(os.path.dirname(__file__), "results", "grades", args.judge_name)
    scores_csv = os.path.join(os.path.dirname(__file__), "results", f"scores__{args.judge_name}.csv")
    detail_csv = os.path.join(os.path.dirname(__file__), "results", f"criteria_detail__{args.judge_name}.csv")

    if not os.path.isdir(grades_dir):
        print(f"No grades found at {grades_dir} -- run judge.py with --judge-name {args.judge_name} first.")
        return

    rubric_by_id = {}
    if os.path.exists(RUBRIC_PATH):
        with open(RUBRIC_PATH) as f:
            for line in f:
                r = json.loads(line)
                rubric_by_id[r["question_id"]] = {c["criterion_id"]: c for c in r["criteria"]}

    score_rows = []
    detail_rows = []

    for model_name in os.listdir(grades_dir):
        model_dir = os.path.join(grades_dir, model_name)
        if not os.path.isdir(model_dir):
            continue
        for fname in os.listdir(model_dir):
            if not fname.endswith(".json"):
                continue
            with open(os.path.join(model_dir, fname)) as f:
                grade = json.load(f)

            qid = grade["question_id"]
            method = grade.get("method")

            if method == "rubric" and qid in rubric_by_id:
                criteria_map = rubric_by_id[qid]
                satisfied = {r["criterion_id"]: r["satisfied"] for r in grade["criteria_results"]}
                score_fn = METHODS[args.method]
                kwargs = {"cap": args.cap} if args.method == "required_gate" else {}
                score = score_fn(list(criteria_map.values()), satisfied, **kwargs)

                for r in grade["criteria_results"]:
                    c = criteria_map.get(r["criterion_id"], {})
                    detail_rows.append({
                        "judge": args.judge_name, "model": model_name, "question_id": qid,
                        "criterion_id": r["criterion_id"], "criterion": c.get("criterion"),
                        "criterion_type": c.get("criterion_type"), "points": c.get("points"),
                        "satisfied": r["satisfied"], "rationale": r.get("rationale"),
                    })

            elif method == "holistic":
                score = grade.get("score")

            else:  # n/a or judge_error
                score = None

            score_rows.append({
                "judge": args.judge_name, "model": model_name, "question_id": qid,
                "score": score, "scoring_method": args.method if method == "rubric" else method,
            })

    pd.DataFrame(score_rows).to_csv(scores_csv, index=False)
    print(f"Saved {len(score_rows)} scores to {scores_csv} (method='{args.method}' for rubric-graded questions)")

    if detail_rows:
        pd.DataFrame(detail_rows).to_csv(detail_csv, index=False)
        print(f"Saved {len(detail_rows)} per-criterion rows to {detail_csv}")


if __name__ == "__main__":
    main()