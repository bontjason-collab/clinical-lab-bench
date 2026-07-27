"""
run_eval.py

Runs every configured model against every question and saves a raw transcript
per (model, question) pair. Resumable: re-running skips pairs that already have
a saved transcript, so a flaky call or an added model doesn't cost you a full
re-run.

Usage:
    python run_eval.py --config config.yaml
    python run_eval.py --config config.yaml --only-model claude-sonnet-5   # spot rerun
"""

import argparse
import json
import os
import time

import yaml

from attachments import has_all_attachments, resolve_attachments, set_data_root
from models import make_client

RESULTS_DIR = os.path.join(os.path.dirname(__file__), "results", "transcripts")


def load_questions(path):
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--questions", default="data/questions.jsonl")
    ap.add_argument("--only-model", default=None, help="restrict to one model name from config")
    args = ap.parse_args()

    with open(args.config) as f:
        config = yaml.safe_load(f)
    set_data_root(config.get("data_files_root"))  # optional: point at a shared archive instead of data/files/

    questions = load_questions(args.questions)
    print(f"Loaded {len(questions)} questions")

    for model_cfg in config["models"]:
        model_name = model_cfg["name"]
        if args.only_model and model_name != args.only_model:
            continue

        client = make_client(model_cfg["provider"], model_cfg["model_id"])
        out_dir = os.path.join(RESULTS_DIR, model_name)
        os.makedirs(out_dir, exist_ok=True)

        for q in questions:
            out_path = os.path.join(out_dir, f"{q['id']}.json")
            if os.path.exists(out_path):
                continue  # already have a transcript, skip (delete file to force rerun)

            if not has_all_attachments(q):
                print(f"[{model_name}] q{q['id']}: skipping, source files not found locally "
                      f"(see attachments.py docstring)")
                continue

            attachments = resolve_attachments(q)
            print(f"[{model_name}] q{q['id']}: running ({len(attachments)} attachment(s))...")

            t0 = time.time()
            try:
                response_text = client.generate_with_retry(q["question"], attachments)
                error = None
                if not response_text:
                    error = (f"Empty response (stop_reason={client.last_stop_reason}, "
                              f"usage={client.last_usage}, block_types={client.last_block_types})")
            except Exception as e:  # noqa: BLE001
                response_text = None
                error = str(e)

            record = {
                "model": model_name,
                "question_id": q["id"],
                "question": q["question"],
                "response": response_text,
                "error": error,
                "latency_sec": round(time.time() - t0, 2),
            }
            with open(out_path, "w") as f:
                json.dump(record, f, indent=2)

    print("Done. Transcripts saved under results/transcripts/<model_name>/<question_id>.json")


if __name__ == "__main__":
    main()