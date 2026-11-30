"""HTTP API. Run with:  uvicorn claims_extract.api:app"""
from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile

from .extractor import get_client
from .pipeline import extract_estimate, finalize
from .schemas import Estimate

MAX_BYTES = 25 * 1024 * 1024

app = FastAPI(title="claims-estimate-extract", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/extract", response_model=Estimate)
async def extract(file: UploadFile = File(...)) -> Estimate:
    data = await file.read()
    if not data.startswith(b"%PDF"):
        raise HTTPException(status_code=415, detail="Upload a PDF file.")
    if len(data) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="PDF is larger than 25 MB.")
    try:
        client = get_client()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / (Path(file.filename or "estimate.pdf").name)
        path.write_bytes(data)
        return extract_estimate(path, client)


@app.post("/check", response_model=Estimate)
def check(estimate: Estimate) -> Estimate:
    """Re-run the arithmetic checks after a person edits the data. No model call."""
    carried = [f for f in estimate.flags if f.code in {"page_not_extracted", "page_unreadable", "scanned_page"}]
    return finalize(estimate, carried)
