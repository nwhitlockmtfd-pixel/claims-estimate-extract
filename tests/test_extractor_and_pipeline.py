from decimal import Decimal

from claims_extract.extractor import extract_page
from claims_extract.pdf_reader import Page, read_pdf
from claims_extract.pipeline import extract_estimate

from .conftest import ScriptedClient, tool_response

TEXT_PAGE = Page(number=1, text="4. Drip edge 242.00 LF 3.12 9.44 764.48 229.34 535.14 " + "x" * 40, pdf_bytes=b"%PDF-1.4")
GOOD = {"line_items": [{"line_number": 4, "description": "Drip edge", "quantity": "242.00", "unit": "LF", "unit_price": "3.12",
                        "tax": "9.44", "rcv": "764.48", "depreciation": "229.34", "acv": "535.14"}]}
BAD = {"line_items": [{**GOOD["line_items"][0], "quantity": "two hundred", "unit": "242.00"}]}


def no_sleep(_):
    pass


def codes(estimate):
    return {f.code for f in estimate.flags}


# --- one page --------------------------------------------------------------

def test_valid_answer_is_accepted_in_one_call():
    client = ScriptedClient([tool_response(GOOD)])
    result = extract_page(TEXT_PAGE, client)
    assert result.ok and result.model_calls == 1 and result.repairs == 0
    assert result.extraction.line_items[0].rcv == Decimal("764.48")


def test_the_model_is_forced_to_use_the_tool_and_told_not_to_calculate():
    client = ScriptedClient([tool_response(GOOD)])
    extract_page(TEXT_PAGE, client)
    request = client.calls[0]
    assert request["tool_choice"] == {"type": "tool", "name": "emit_page"}
    assert "Never calculate" in request["system"]


def test_invalid_answer_is_sent_back_with_the_exact_errors_then_accepted():
    client = ScriptedClient([tool_response(BAD), tool_response(GOOD)])
    result = extract_page(TEXT_PAGE, client)
    assert result.ok and result.repairs == 1
    feedback = client.calls[1]["messages"][-1]["content"][0]
    assert feedback["type"] == "tool_result" and feedback["is_error"] is True
    assert "line_items.0.quantity" in feedback["content"] and "line_items.0.unit" in feedback["content"]


def test_page_fails_cleanly_when_the_model_never_produces_valid_data():
    client = ScriptedClient([tool_response(BAD)] * 3)
    result = extract_page(TEXT_PAGE, client, max_repairs=2)
    assert not result.ok and "failed validation" in result.error and result.model_calls == 3


def test_transport_errors_are_retried_without_using_up_repair_attempts():
    client = ScriptedClient([ConnectionError("reset"), TimeoutError("slow"), tool_response(GOOD)])
    result = extract_page(TEXT_PAGE, client, sleep=no_sleep)
    assert result.ok and result.repairs == 0 and len(client.calls) == 3


def test_page_fails_cleanly_when_the_api_stays_down():
    client = ScriptedClient([ConnectionError("down")] * 4)
    result = extract_page(TEXT_PAGE, client, transport_retries=3, sleep=no_sleep)
    assert not result.ok and "unreachable" in result.error


def test_truncated_output_is_never_accepted():
    client = ScriptedClient([tool_response(GOOD, stop_reason="max_tokens")])
    assert not extract_page(TEXT_PAGE, client).ok


def test_scanned_page_is_sent_as_a_document_not_as_empty_text():
    scan = Page(number=3, text="  ", pdf_bytes=b"%PDF-1.4 fake")
    client = ScriptedClient([tool_response(GOOD)])
    extract_page(scan, client)
    content = client.calls[0]["messages"][0]["content"]
    assert content[0]["type"] == "document" and content[0]["source"]["media_type"] == "application/pdf"


# --- whole document, using the generated sample PDF -------------------------

def test_sample_pdf_has_a_text_layer_on_both_pages(samples):
    pages = read_pdf(samples / "sample_estimate.pdf")
    assert [p.number for p in pages] == [1, 2] and all(p.has_text for p in pages)
    assert "EX-2026-004417" in pages[0].text and "8,616.45" in pages[0].text


def test_end_to_end_clean_run(samples, data):
    client = ScriptedClient([tool_response(data.page_payload(1)), tool_response(data.page_payload(2))])
    estimate = extract_estimate(samples / "sample_estimate.pdf", client)
    assert len(estimate.line_items) == 8
    assert [l.page for l in estimate.line_items] == [1, 1, 1, 1, 1, 2, 2, 2]
    assert estimate.header.claim_number == "EX-2026-004417"
    assert estimate.totals.net_claim == Decimal(data.totals()["net_claim"])
    assert estimate.flags == [] and estimate.needs_review is False


def test_end_to_end_hallucinated_line_is_caught_two_ways(samples, data):
    page_one = data.page_payload(1)
    page_one["line_items"].append({"line_number": 9, "description": "Ice & water barrier", "quantity": "200", "unit": "SF",
                                   "unit_price": "1.95", "tax": "0", "rcv": "390.00", "depreciation": "0", "acv": "390.00"})
    client = ScriptedClient([tool_response(page_one), tool_response(data.page_payload(2))])
    estimate = extract_estimate(samples / "sample_estimate.pdf", client)
    assert {"not_found_on_page", "rcv_total_mismatch"} <= codes(estimate)
    assert estimate.needs_review is True


def test_end_to_end_one_page_fails_and_the_rest_still_comes_back(samples, data):
    client = ScriptedClient([ConnectionError("down")] * 4 + [tool_response(data.page_payload(2))])
    estimate = extract_estimate(samples / "sample_estimate.pdf", client, sleep=no_sleep)
    assert estimate.failed_pages == [1]
    assert len(estimate.line_items) == 3
    assert {"page_not_extracted", "rcv_total_mismatch"} <= codes(estimate)
    assert estimate.needs_review is True


def test_page_the_model_marks_unreadable_is_flagged_not_guessed(samples, data):
    client = ScriptedClient([tool_response({"unreadable": True, "notes": "Amounts column is cut off."}), tool_response(data.page_payload(2))])
    estimate = extract_estimate(samples / "sample_estimate.pdf", client)
    assert estimate.failed_pages == [1] and "page_unreadable" in codes(estimate)
