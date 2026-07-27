"""
parse_questions.py

Converts the curated "Clinical_Lab_Bench.xlsx" question bank (the "Question Main"
sheet) into a canonical JSONL file, one question per line. Every other script in
this harness (run_eval.py, judge.py, aggregate.py) reads from this JSONL, so the
xlsx is only ever touched here.

Usage:
    python parse_questions.py --xlsx Clinical_Lab_Bench.xlsx --out data/questions.jsonl
"""

import argparse
import json
import re

import pandas as pd


def parse_json_list(cell):
    """Cells like files / sources are stored as string reprs of JSON lists, e.g.
    '["/diqa/labcorp_40001/"]'. Falls back to [] on blank/malformed cells."""
    if cell is None or (isinstance(cell, float) and pd.isna(cell)):
        return []
    if isinstance(cell, list):
        return cell
    s = str(cell).strip()
    if not s:
        return []
    try:
        val = json.loads(s)
        return val if isinstance(val, list) else [val]
    except json.JSONDecodeError:
        # last resort: split on commas if someone hand-typed "a, b"
        return [x.strip().strip('"[]') for x in s.split(",") if x.strip()]


def yn(cell):
    """Yes/No -> True/False/None"""
    if cell is None or (isinstance(cell, float) and pd.isna(cell)):
        return None
    return str(cell).strip().lower() == "yes"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--xlsx", default="Clinical_Lab_Bench.xlsx")
    ap.add_argument("--sheet", default="Question Main")
    ap.add_argument("--out", default="data/questions.jsonl")
    args = ap.parse_args()

    df = pd.read_excel(args.xlsx, sheet_name=args.sheet)
    df.columns = [re.sub(r"\s+$", "", str(c)).strip() for c in df.columns]  # strip trailing space e.g. "id "

    records = []
    for _, row in df.iterrows():
        if pd.isna(row.get("id")):
            continue  # skip blank rows

        rec = {
            "id": str(int(row["id"])) if str(row["id"]).replace(".0", "").isdigit() else str(row["id"]),
            "parent_id": str(row.get("parent_id")) if not pd.isna(row.get("parent_id")) else None,
            "version": row.get("version"),
            "question": row.get("question"),
            "ideal": row.get("ideal"),
            "key_passage": row.get("key_passage") if not pd.isna(row.get("key_passage")) else None,
            "files": parse_json_list(row.get("files")),
            "file_description": row.get("file_description") if not pd.isna(row.get("file_description")) else None,
            "sources": parse_json_list(row.get("sources")),
            "is_opensource": row.get("is_opensource"),
            "tags": {
                "L1_retrieval": yn(row.get("tag1_L1")),
                "L2_interpretation": yn(row.get("tag2_L2")),
                "L3_cross_document": yn(row.get("tag3_L3")),
                "L4_calculation": yn(row.get("tag4_L4")),
                "L5_reasoning": yn(row.get("tag5_L5")),
                "source_type": row.get("tag6_sc1"),          # url / pdf / doc / jpeg / png
                "source_modality": row.get("tag7_SC2"),       # Text / Table / Figure-image / Mixed
                "document_scope": row.get("tag8_SC3"),        # Single-Document / Multiple-Document
                "num_source_docs": row.get("tag9_SC4"),
                "category_clinical": row.get("tag10_cd"),     # clinical domain, e.g. diqa
                "category_operation": row.get("tag11_od"),    # ops domain, e.g. clposao
            },
        }
        records.append(rec)

    with open(args.out, "w") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")

    print(f"Wrote {len(records)} questions to {args.out}")


if __name__ == "__main__":
    main()
