"""
parse_rubric.py

Instrumented to print a checkpoint after every major step, for visibility
into exactly where it is at any point during a run.

Usage:
    python parse_rubric.py --xlsx "Clinical Lab Bench.xlsx"
"""

print("[1/6] Script started", flush=True)

import argparse
import json
from collections import defaultdict

print("[2/6] Basic imports done", flush=True)

import pandas as pd

print("[3/6] pandas imported, version:", pd.__version__, flush=True)

VALID_TYPES = {"required", "supporting", "penalize"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--xlsx", default="Clinical Lab Bench.xlsx")
    ap.add_argument("--sheet", default="Rubric Criteria")
    ap.add_argument("--out", default="data/rubric.jsonl")
    args = ap.parse_args()
    print(f"[4/6] Args parsed: xlsx={args.xlsx!r} sheet={args.sheet!r}", flush=True)

    df = pd.read_excel(args.xlsx, sheet_name=args.sheet)
    print(f"[5/6] Excel read OK: {len(df)} rows, columns={list(df.columns)}", flush=True)

    by_question = defaultdict(list)
    warnings = []

    for i, (_, row) in enumerate(df.iterrows()):
        print(f"  processing row {i}...", flush=True)
        if pd.isna(row.get("question_id")):
            continue

        qid = str(int(row["question_id"])) if str(row["question_id"]).replace(".0", "").isdigit() else str(row["question_id"])
        ctype = str(row.get("criterion_type", "")).strip().lower()
        if ctype not in VALID_TYPES:
            warnings.append(f"  [warn] {row.get('criterion_id')}: criterion_type '{ctype}' not in {VALID_TYPES}, skipping row")
            continue

        try:
            points = float(row.get("points"))
        except (TypeError, ValueError):
            warnings.append(f"  [warn] {row.get('criterion_id')}: points is not a number, skipping row")
            continue

        by_question[qid].append({
            "criterion_id": str(row.get("criterion_id")),
            "criterion": row.get("criterion"),
            "points": points,
            "criterion_type": ctype,
            "clinical_rationale": row.get("clinical_rationale") if not pd.isna(row.get("clinical_rationale")) else None,
        })

    print(f"[6/6] Row processing done. {len(by_question)} questions with criteria.", flush=True)

    with open(args.out, "w") as f:
        for qid, criteria in by_question.items():
            f.write(json.dumps({"question_id": qid, "criteria": criteria}) + "\n")

    print(f"DONE. Wrote rubrics for {len(by_question)} questions to {args.out}", flush=True)
    for w in warnings:
        print(w)


if __name__ == "__main__":
    main()
