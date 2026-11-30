import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from claims_extract import mcp_server
from claims_extract.api import app
from claims_extract.retrieval import NOT_FOUND, PolicyIndex, answer_question, chunk_page

from .conftest import ScriptedClient, tool_response

# --- retrieval -------------------------------------------------------------


@pytest.fixture(scope="module")
def index(samples):
    return PolicyIndex.from_pdf(samples / "sample_policy.pdf")


@pytest.mark.parametrize(
    "question,page,phrase",
    [
        ("How long do I have to claim the withheld depreciation?", 1, "180 days"),
        ("Does the policy pay to match undamaged siding color?", 2, "does not match"),
        ("How much is available for building code upgrades?", 2, "10 percent"),
        ("When is the sworn proof of loss due?", 2, "60 days"),
        ("Which deductible applies to hail?", 1, "Wind/Hail deductible"),
    ],
)
def test_search_finds_the_right_page_and_wording(index, question, page, phrase):
    top = index.search(question, k=2)
    assert any(h.passage.page == page and phrase in h.passage.text for h in top)


def test_search_returns_nothing_for_an_unrelated_question(index):
    assert index.search("zebra quantum helicopter") == []


def test_chunks_overlap_so_a_sentence_is_not_cut_in_half():
    words = [f"w{i}" for i in range(250)]
    chunks = chunk_page(" ".join(words), max_words=100, overlap=20)
    assert len(chunks) == 3 and chunks[1].split()[0] == "w80" and chunks[-1].split()[-1] == "w249"


def answer(payload):
    return tool_response(payload, name="emit_answer")


def test_answer_with_a_real_quote_is_returned_with_its_page(index):
    hit = index.search("withheld depreciation 180 days")[0].passage
    client = ScriptedClient([answer({"supported": True, "answer": "Within 180 days of the ACV payment.",
                                     "citations": [{"passage_id": hit.id, "quote": "within 180 days after the date"}]})])
    result = answer_question("How long to claim withheld depreciation?", index, client)
    assert result.supported and result.citations[0].page == 1


def test_answer_with_a_made_up_quote_is_thrown_away(index):
    hit = index.search("withheld depreciation 180 days")[0].passage
    client = ScriptedClient([answer({"supported": True, "answer": "You have one year.",
                                     "citations": [{"passage_id": hit.id, "quote": "within one year of the date of loss"}]})])
    result = answer_question("How long to claim withheld depreciation?", index, client)
    assert result.supported is False and result.answer == NOT_FOUND


def test_answer_citing_a_passage_that_was_never_retrieved_is_thrown_away(index):
    client = ScriptedClient([answer({"supported": True, "answer": "Yes.", "citations": [{"passage_id": 9999, "quote": "we will pay for matching"}]})])
    assert answer_question("Is matching covered for siding?", index, client).supported is False


def test_no_model_call_is_made_when_nothing_is_retrieved(index):
    client = ScriptedClient([])
    assert answer_question("zebra quantum helicopter", index, client).supported is False
    assert client.calls == []


# --- MCP server ------------------------------------------------------------


@pytest.fixture
def data_dir(samples, monkeypatch):
    monkeypatch.setenv("CLAIMS_DATA_DIR", str(samples))
    return samples


def test_mcp_server_exposes_the_four_tools():
    names = {tool.name for tool in asyncio.run(mcp_server.mcp.list_tools())}
    assert names == {"list_documents", "extract_estimate", "check_estimate", "search_policy"}


def test_mcp_lists_only_pdfs_in_the_data_folder(data_dir):
    assert mcp_server.list_documents() == ["sample_estimate.pdf", "sample_policy.pdf"]


@pytest.mark.parametrize("path", ["../../etc/passwd", "/etc/passwd", "../sample_estimate.pdf"])
def test_mcp_refuses_paths_outside_the_data_folder(data_dir, path):
    with pytest.raises((ValueError, FileNotFoundError)):
        mcp_server.safe_path(path)


def test_mcp_refuses_non_pdf_files(data_dir):
    (data_dir / "notes.txt").write_text("hello")
    with pytest.raises(ValueError):
        mcp_server.safe_path("notes.txt")


def test_mcp_search_policy_returns_page_numbers(data_dir):
    results = mcp_server.search_policy("sample_policy.pdf", "appraisal demand appraiser")
    assert results and results[0]["page"] == 2 and "appraisal" in results[0]["text"].lower()


def test_mcp_extract_runs_the_full_pipeline(data_dir, data, monkeypatch):
    client = ScriptedClient([tool_response(data.page_payload(1)), tool_response(data.page_payload(2))])
    monkeypatch.setattr(mcp_server, "get_client", lambda: client)
    result = mcp_server.extract_estimate("sample_estimate.pdf")
    json.dumps(result)  # must be plain JSON for the protocol
    assert result["needs_review"] is False and len(result["line_items"]) == 8

    result["line_items"][0]["rcv"] = "9999.00"  # a person fat-fingers a correction
    recheck = mcp_server.check_estimate(result)
    assert recheck["needs_review"] is True


def test_mcp_tool_call_over_the_protocol_layer(data_dir):
    result = asyncio.run(mcp_server.mcp.call_tool("search_policy", {"file": "sample_policy.pdf", "query": "building code upgrade"}))
    assert "10 percent" in json.dumps(result, default=str)


# --- HTTP API --------------------------------------------------------------

http = TestClient(app)


def test_health():
    assert http.get("/health").json() == {"status": "ok"}


def test_extract_rejects_files_that_are_not_pdfs():
    assert http.post("/extract", files={"file": ("x.pdf", b"hello", "application/pdf")}).status_code == 415


def test_extract_reports_a_missing_api_key_instead_of_crashing(samples, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    pdf = (samples / "sample_estimate.pdf").read_bytes()
    response = http.post("/extract", files={"file": ("e.pdf", pdf, "application/pdf")})
    assert response.status_code == 503 and "ANTHROPIC_API_KEY" in response.json()["detail"]


def test_extract_and_recheck_over_http(samples, data, monkeypatch):
    from claims_extract import api

    client = ScriptedClient([tool_response(data.page_payload(1)), tool_response(data.page_payload(2))])
    monkeypatch.setattr(api, "get_client", lambda: client)
    pdf = (samples / "sample_estimate.pdf").read_bytes()
    body = http.post("/extract", files={"file": ("e.pdf", pdf, "application/pdf")}).json()
    assert body["needs_review"] is False

    body["totals"]["deductible"] = "2500.00"
    assert http.post("/check", json=body).json()["needs_review"] is True
