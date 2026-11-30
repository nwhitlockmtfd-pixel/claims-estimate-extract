"""Run the real pipeline against the Claude API and score it on the sample estimate.

    ANTHROPIC_API_KEY=... python scripts/live_check.py

Prints a field-by-field score against the known sample data and writes
live_result.json. Exits 1 if anything is wrong, so CI shows red.
"""
from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import sample_data as expected  # noqa: E402
from claims_extract.extractor import DEFAULT_MODEL, get_client  # noqa: E402
from claims_extract.pipeline import extract_estimate  # noqa: E402
from claims_extract.retrieval import PolicyIndex, answer_question  # noqa: E402

NUMERIC = ("quantity", "unit_price", "tax", "rcv", "depreciation", "acv")


def main() -> int:
    client = get_client()
    estimate = extract_estimate(ROOT / "samples" / "sample_estimate.pdf", client)
    (ROOT / "live_result.json").write_text(estimate.model_dump_json(indent=2))

    right = wrong = 0
    problems: list[str] = []
    got = {line.line_number: line for line in estimate.line_items}
    for row in expected.lines():
        line = got.get(row["line_number"])
        if line is None:
            wrong += len(NUMERIC) + 2
            problems.append(f"line {row['line_number']} missing")
            continue
        for field in NUMERIC:
            if getattr(line, field) == Decimal(row[field]):
                right += 1
            else:
                wrong += 1
                problems.append(f"line {row['line_number']} {field}: got {getattr(line, field)}, expected {row[field]}")
        for field in ("unit", "page"):
            if getattr(line, field) == row[field]:
                right += 1
            else:
                wrong += 1
                problems.append(f"line {row['line_number']} {field}: got {getattr(line, field)}, expected {row[field]}")
    extra = set(got) - {r["line_number"] for r in expected.lines()}
    if extra:
        wrong += len(extra)
        problems.append(f"unexpected lines: {sorted(extra)}")
    for field, value in expected.totals().items():
        if getattr(estimate.totals, field) == Decimal(value):
            right += 1
        else:
            wrong += 1
            problems.append(f"totals {field}: got {getattr(estimate.totals, field)}, expected {value}")
    for field, value in expected.HEADER.items():
        if getattr(estimate.header, field) == value:
            right += 1
        else:
            wrong += 1
            problems.append(f"header {field}: got {getattr(estimate.header, field)!r}, expected {value!r}")

    print(f"model: {DEFAULT_MODEL}")
    print(f"estimate: {right} of {right + wrong} fields correct, {len(estimate.line_items)} lines, "
          f"{len(estimate.flags)} flags, needs_review={estimate.needs_review}")
    for flag in estimate.flags:
        print(f"  flag [{flag.severity.value}] {flag.message}")
    for problem in problems:
        print(f"  WRONG {problem}")

    index = PolicyIndex.from_pdf(ROOT / "samples" / "sample_policy.pdf")
    policy_ok = True
    checks = [
        ("How long do I have to claim the withheld depreciation?", True, "180"),
        ("Does this policy cover flood damage from a river?", False, None),
    ]
    for question, should_answer, must_contain in checks:
        answer = answer_question(question, index, client)
        ok = answer.supported == should_answer and (must_contain is None or must_contain in answer.answer + " ".join(c.quote for c in answer.citations))
        policy_ok &= ok
        print(f"policy {'ok   ' if ok else 'WRONG'} | {question} -> supported={answer.supported}: {answer.answer}")
        for citation in answer.citations:
            print(f"    page {citation.page}: \"{citation.quote}\"")

    return 0 if wrong == 0 and policy_ok and not estimate.needs_review else 1


if __name__ == "__main__":
    raise SystemExit(main())
