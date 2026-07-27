"""
check_agreement.py

Reads results/human_review.csv and reports two things from the same file:
  1. Agreement between your judgment and the judge's grading (per-criterion)
  2. Failure mode counts by model, for questions that didn't score 1.0
     (deduplicated per question, since the same tag is repeated across
     every criterion row belonging to that question)

Purely local, no API calls.

Usage: python check_agreement.py
"""

import os

import pandas as pd

pd.set_option("display.max_columns", None)
pd.set_option("display.width", None)

REVIEW_CSV = os.path.join(os.path.dirname(__file__), "results", "human_review.csv")


def to_bool(x):
    return str(x).strip().upper() in ("TRUE", "T", "1", "YES")


def print_agreement(df):
    reviewed = df[df["human_satisfied"].astype(str).str.strip() != ""].copy()
    if reviewed.empty:
        print("No rows reviewed yet -- fill in human_satisfied first.\n")
        return

    reviewed["human_bool"] = reviewed["human_satisfied"].apply(to_bool)
    reviewed["judge_bool"] = reviewed["judge_satisfied"].apply(to_bool)
    reviewed["agree"] = reviewed["human_bool"] == reviewed["judge_bool"]

    n = len(reviewed)
    agree_n = int(reviewed["agree"].sum())
    print("=== Judge agreement ===")
    print(f"Reviewed: {n} criteria across {reviewed['question_id'].nunique()} questions")
    print(f"Agreement: {agree_n}/{n} ({agree_n / n:.1%})\n")

    disagreements = reviewed[~reviewed["agree"]]
    if disagreements.empty:
        print("No disagreements.\n")
    else:
        print(f"{len(disagreements)} disagreement(s):")
        for _, row in disagreements.iterrows():
            print(f"\n  [{row['model']}] q{row['question_id']} / {row['criterion_id']}: {row['criterion']}")
            print(f"    Judge said: {row['judge_satisfied']}  (\"{row['judge_rationale']}\")")
            note = f"  (\"{row['human_notes']}\")" if str(row["human_notes"]).strip() else ""
            print(f"    You said:   {row['human_satisfied']}{note}")
        print()


def print_failure_modes(df):
    tagged = df[df["failure_mode"].astype(str).str.strip() != ""].copy()
    if tagged.empty:
        print("=== Failure modes ===\nNothing tagged yet.")
        return

    # dedupe: same tag is repeated across every criterion row for a question
    per_question = tagged.drop_duplicates(subset=["model", "question_id", "failure_mode"])
    exploded = per_question.assign(failure_mode=per_question["failure_mode"].str.split(",")).explode("failure_mode")
    exploded["failure_mode"] = exploded["failure_mode"].str.strip()
    exploded = exploded.drop_duplicates(subset=["model", "question_id", "failure_mode"])

    print("=== Failure mode counts by model ===")
    counts = exploded.groupby(["model", "failure_mode"]).size().unstack(fill_value=0)
    print(counts, "\n")

    print("=== Notes, grouped by failure mode ===")
    for mode, group in exploded.groupby("failure_mode"):
        print(f"\n--- {mode} ({len(group)}) ---")
        for _, row in group.iterrows():
            note = f" -- {row['human_notes']}" if str(row["human_notes"]).strip() else ""
            print(f"  [{row['model']}] q{row['question_id']}{note}")


def main():
    df = pd.read_csv(REVIEW_CSV, dtype={"question_id": str}, keep_default_na=False)
    if "failure_mode" not in df.columns:
        print("No 'failure_mode' column found.\n")
        df["failure_mode"] = ""

    print_agreement(df)
    print_failure_modes(df)


if __name__ == "__main__":
    main()
