"""
attachments.py

Resolves a question's `files` list (e.g. ["diqa/FDA_40004"]) to actual local
files the model clients can attach.

DATA_FILES_ROOT points at wherever your real source-document archive lives.
By default it's this project's own data/files/ folder (copy files there if
you want a fully self-contained project). If you'd rather point directly at
an existing shared document archive without duplicating anything, set
`data_files_root` in config.yaml -- run_eval.py wires that up automatically
at startup.

Matching logic: for each `files` entry like "diqa/FDA_40004", the first path
segment is a category (a subfolder directly under DATA_FILES_ROOT), and the
remainder is a match key. Every pdf/png/jpg found anywhere under that category
folder is compared to the match key after normalizing both sides (lowercase,
strip extension, collapse any "_pdf"/"pdf_" token, strip stray slashes/
underscores) -- this handles the common real-world mismatch where the
spreadsheet's `files` column omits "_pdf" from a name the actual file includes
(e.g. spreadsheet says "ARUP_40002_01", real file is "ARUP_pdf_40002_01.pdf").

This deliberately does NOT fuzzy-match category folder names -- if the
spreadsheet says "diaq" or "diaqa" and the real folder is "diqa", that's a
spreadsheet typo to fix, not something this script should silently guess
around. A category mismatch surfaces as an explicit warning, never a silent
wrong match.
"""

import mimetypes
import os
import re

DATA_FILES_ROOT = os.path.join(os.path.dirname(__file__), "data", "files")


def set_data_root(path):
    """Override DATA_FILES_ROOT, e.g. to point at a shared archive instead of
    this project's own data/files/ folder. Called from run_eval.py/judge.py
    at startup if config.yaml sets `data_files_root`."""
    global DATA_FILES_ROOT
    if path:
        DATA_FILES_ROOT = path


def _normalize(name: str) -> str:
    name = os.path.splitext(name)[0]  # drop extension
    name = name.lower().strip("/\\ ")
    name = re.sub(r"[_\-]?pdf[_\-]?", "_", name)  # collapse any "pdf" token to one underscore
    name = re.sub(r"_+", "_", name).strip("_")
    return name


def _match_files_for_entry(entry: str, quiet: bool = False) -> list[dict]:
    parts = entry.strip("/\\ ").replace("\\", "/").split("/")
    category = parts[0]
    match_key = _normalize(parts[-1])
    category_dir = os.path.join(DATA_FILES_ROOT, category)

    if not os.path.isdir(category_dir):
        if not quiet:
            print(f"  [warn] category folder not found: {category_dir}")
        return []

    matches = []
    for root, _, files in os.walk(category_dir):
        for fname in files:
            if _normalize(fname) == match_key:
                mime, _ = mimetypes.guess_type(fname)
                if mime in ("application/pdf", "image/png", "image/jpeg"):
                    matches.append({"path": os.path.join(root, fname), "mime_type": mime})

    if not matches and not quiet:
        available = sorted(f for _, _, fs in os.walk(category_dir) for f in fs)
        print(f"  [warn] no file matching '{parts[-1]}' (normalized: '{match_key}') found in {category_dir}")
        print(f"         files present there: {available}")

    return matches


def resolve_attachments(question: dict) -> list[dict]:
    attachments = []
    for entry in question.get("files", []):
        attachments.extend(_match_files_for_entry(entry))
    return attachments


def has_all_attachments(question: dict) -> bool:
    if not question.get("files"):
        return True
    return all(_match_files_for_entry(entry, quiet=True) for entry in question["files"])