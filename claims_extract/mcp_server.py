"""MCP server: lets Claude (Desktop, Code, or the Agent SDK) use this toolkit.

Run it with:  python -m claims_extract.mcp_server

Three tools are exposed. All of them are read-only: they read files under one
configured folder and return data. Nothing here sends, files or submits
anything, so a person stays between the agent and the carrier.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from .extractor import get_client
from .pipeline import extract_estimate as run_extract
from .pipeline import finalize
from .retrieval import PolicyIndex
from .schemas import Estimate

mcp = FastMCP("claims-extract")


def data_root() -> Path:
    return Path(os.environ.get("CLAIMS_DATA_DIR", "./claims_data")).resolve()


def safe_path(relative: str) -> Path:
    """Resolve a file inside the data folder and refuse anything outside it."""
    root = data_root()
    candidate = (root / relative).resolve()
    if candidate != root and root not in candidate.parents:
        raise ValueError(f"{relative!r} is outside the claims data folder")
    if not candidate.is_file():
        raise FileNotFoundError(f"no such file in the claims data folder: {relative}")
    if candidate.suffix.lower() != ".pdf":
        raise ValueError("only PDF files can be read")
    return candidate


@mcp.tool()
def list_documents() -> list[str]:
    """List the PDF files available in the claims data folder."""
    root = data_root()
    if not root.is_dir():
        return []
    return sorted(str(p.relative_to(root)) for p in root.rglob("*.pdf"))


@mcp.tool()
def extract_estimate(file: str) -> dict[str, Any]:
    """Extract every line item, the header and the totals from an estimate PDF.

    Returns structured data plus `flags` and `needs_review`. If needs_review is
    true, show the flags to the user and do not treat the numbers as final.
    """
    estimate = run_extract(safe_path(file), get_client())
    return estimate.model_dump(mode="json")


@mcp.tool()
def check_estimate(estimate: dict[str, Any]) -> dict[str, Any]:
    """Re-run the arithmetic checks on estimate data, for example after a person corrects a line.

    Uses no model. Returns the flags and whether review is still needed.
    """
    parsed = Estimate.model_validate(estimate)
    carried = [f for f in parsed.flags if f.code in {"page_not_extracted", "page_unreadable", "scanned_page"}]
    checked = finalize(parsed, carried)
    return {"needs_review": checked.needs_review, "flags": [f.model_dump(mode="json") for f in checked.flags]}


@mcp.tool()
def search_policy(file: str, query: str, max_results: int = 4) -> list[dict[str, Any]]:
    """Find the passages of a policy PDF most relevant to a question.

    Returns passages with page numbers. Quote them exactly and cite the page;
    if nothing relevant comes back, say the policy text does not address it.
    """
    index = PolicyIndex.from_pdf(safe_path(file))
    hits = index.search(query, k=max(1, min(max_results, 10)))
    return [{"passage_id": h.passage.id, "page": h.passage.page, "score": h.score, "text": h.passage.text} for h in hits]


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
