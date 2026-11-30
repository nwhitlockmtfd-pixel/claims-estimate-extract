"""Command line entry point.

    python -m claims_extract estimate samples/sample_estimate.pdf -o out.json
    python -m claims_extract check out.json
    python -m claims_extract policy samples/sample_policy.pdf "Is matching covered?"
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .extractor import get_client
from .pipeline import extract_estimate, finalize
from .retrieval import PolicyIndex, answer_question
from .schemas import Estimate


def _print_flags(estimate: Estimate) -> None:
    status = "NEEDS REVIEW" if estimate.needs_review else "clean"
    print(f"{estimate.source_file}: {len(estimate.line_items)} lines, {len(estimate.flags)} flags, {status}", file=sys.stderr)
    for flag in estimate.flags:
        where = f" p{flag.page}" if flag.page else ""
        print(f"  [{flag.severity.value}]{where} {flag.message}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="claims_extract")
    sub = parser.add_subparsers(dest="command", required=True)

    p_est = sub.add_parser("estimate", help="extract an estimate PDF to JSON")
    p_est.add_argument("pdf")
    p_est.add_argument("-o", "--output")

    p_chk = sub.add_parser("check", help="re-run the arithmetic checks on extracted JSON (no model)")
    p_chk.add_argument("json")

    p_pol = sub.add_parser("policy", help="search a policy PDF")
    p_pol.add_argument("pdf")
    p_pol.add_argument("question")
    p_pol.add_argument("--answer", action="store_true", help="have Claude answer with verified quotes")

    args = parser.parse_args(argv)

    if args.command == "estimate":
        estimate = extract_estimate(args.pdf, get_client())
        text = estimate.model_dump_json(indent=2)
        if args.output:
            Path(args.output).write_text(text)
        else:
            print(text)
        _print_flags(estimate)
        return 1 if estimate.needs_review else 0

    if args.command == "check":
        estimate = Estimate.model_validate_json(Path(args.json).read_text())
        carried = [f for f in estimate.flags if f.code in {"page_not_extracted", "page_unreadable", "scanned_page"}]
        estimate = finalize(estimate, carried)
        _print_flags(estimate)
        return 1 if estimate.needs_review else 0

    index = PolicyIndex.from_pdf(args.pdf)
    if args.answer:
        print(answer_question(args.question, index, get_client()).model_dump_json(indent=2))
    else:
        hits = index.search(args.question)
        print(json.dumps([{"page": h.passage.page, "score": h.score, "text": h.passage.text} for h in hits], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
