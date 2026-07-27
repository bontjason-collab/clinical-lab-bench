"""
aggregate.py

Reads results/scores__<judge_name>.csv (produced by score.py) and prints
summary tables. Reports THREE numbers per model, not one, because they
answer different questions:

  - completion_rate: did the model return a usable answer at all
    (reliability -- a rate-limit or context-limit failure counts against it)
  - accuracy_if_attempted: correctness ONLY among questions it actually
    answered (pure reasoning capability, ignores reliability)
  - accuracy_overall: correctness treating any non-answer as a 0
    (the "would this actually work for my user" number -- this is the
    headline metric for a deployment-readiness read, since a lab worker
    hitting a silent failure has no path to work around it)

With ~20 questions these breakdowns are directional, not statistically
robust -- useful for spotting "this model falls apart on L4 calculation
questions" patterns to investigate, not for precise ranking.

Usage:
    python aggregate.py --judge-name claude-opus-4-8
"""

import argparse
import json
import os

import pandas as pd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge-name", required=True, help="which judge's scores to summarize")
    args = ap.parse_args()

    scores_csv = os.path.join(os.path.dirname(__file__), "results", f"scores__{args.judge_name}.csv")
    questions_path = os.path.join(os.path.dirname(__file__), "data", "questions.jsonl")
    out_csv = os.path.join(os.path.dirname(__file__), "results", f"summary__{args.judge_name}.csv")

    if not os.path.exists(scores_csv):
        print(f"No scores found at {scores_csv} -- run judge.py then score.py --judge-name {args.judge_name} first.")
        return

    questions_by_id = {}
    with open(questions_path) as f:
        for line in f:
            q = json.loads(line)
            questions_by_id[q["id"]] = q

    scores = pd.read_csv(scores_csv, dtype={"question_id": str})

    rows = []
    for _, row in scores.iterrows():
        q = questions_by_id.get(row["question_id"], {})
        tags = q.get("tags", {})
        rows.append({
            "model": row["model"],
            "question_id": row["question_id"],
            "score": row["score"],
            "scoring_method": row["scoring_method"],
            "category_clinical": tags.get("category_clinical"),
            "document_scope": tags.get("document_scope"),
            **{k: v for k, v in tags.items() if k.startswith("L")},
        })

    df = pd.DataFrame(rows)
    if df.empty:
        print("No scores found yet.")
        return

    df.to_csv(out_csv, index=False)
    print(f"Saved combined results to {out_csv}\n")

    print("=== Reliability + accuracy by model ===")
    summary = df.groupby("model").apply(lambda g: pd.Series({
        "n_questions": len(g),
        "completion_rate": g["score"].notna().mean(),
        "accuracy_if_attempted": g["score"].mean(),          # pandas skips NaN by default
        "accuracy_overall": g["score"].fillna(0).mean(),      # non-answers count as 0
    }), include_groups=False)
    print(summary.sort_values("accuracy_overall", ascending=False).round(3), "\n")

    print("=== Accuracy_overall by cognitive-operation tag (failures count as 0) ===")
    for level in ["L1_retrieval", "L2_interpretation", "L3_cross_document", "L4_calculation", "L5_reasoning"]:
        if level not in df.columns:
            continue
        sub = df[df[level] == True]  # noqa: E712
        if sub.empty:
            continue
        print(f"-- {level} --")
        print(sub.groupby("model")["score"].apply(lambda s: s.fillna(0).mean()).sort_values(ascending=False).round(3))
        print()

    print("=== Accuracy_overall by clinical category (failures count as 0) ===")
    print(df.groupby(["category_clinical", "model"])["score"].apply(lambda s: s.fillna(0).mean()).unstack().round(3))


if __name__ == "__main__":
    main()