from decimal import Decimal

import pytest
from pydantic import ValidationError

from claims_extract.pipeline import finalize
from claims_extract.reconcile import check_grounding, reconcile
from claims_extract.schemas import Estimate, ExtractedLine, Header, LineItem, Totals, page_tool_schema


def line(**overrides):
    base = dict(page=1, line_number=1, section="Roof", description="Drip edge", quantity="242.00", unit="LF",
                unit_price="3.12", tax="9.44", rcv="764.48", depreciation="229.34", acv="535.14")
    base.update(overrides)
    return ExtractedLine(**base)


def estimate_from(data) -> Estimate:
    return Estimate(
        source_file="sample.pdf", page_count=2, model_used="test",
        header=Header(**data.HEADER),
        line_items=[ExtractedLine(**row) for row in data.lines()],
        totals=Totals(**data.totals()),
    )


def codes(flags):
    return {f.code for f in flags}


# --- schemas ---------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [("1,234.56", "1234.56"), ("$8,616.45", "8616.45"), ("(12.00)", "-12.00"), ("<12.00>", "-12.00"), (7.85, "7.85")])
def test_money_is_parsed_the_way_estimates_print_it(raw, expected):
    assert Totals(rcv_total=raw).rcv_total == Decimal(expected)


def test_float_input_does_not_pick_up_binary_noise():
    assert LineItem(description="Ridge cap", quantity=64, unit="lf", unit_price=7.85, rcv=502.4, acv=502.4).unit_price == Decimal("7.85")


def test_unit_is_normalised_and_garbage_is_rejected():
    assert line(unit=" sq ").unit == "SQ"
    with pytest.raises(ValidationError):
        line(unit="28.67")


@pytest.mark.parametrize("field,value", [("quantity", "0"), ("rcv", "-5"), ("unit_price", "abc"), ("description", "x")])
def test_bad_line_values_are_rejected(field, value):
    with pytest.raises(ValidationError):
        line(**{field: value})


def test_unknown_fields_are_rejected_so_the_model_cannot_invent_columns():
    with pytest.raises(ValidationError):
        line(overhead_and_profit="100.00")


def test_tool_schema_is_self_contained():
    schema = page_tool_schema()
    assert "$ref" not in str(schema) and "$defs" not in schema
    assert schema["properties"]["line_items"]["items"]["properties"]["rcv"]


# --- reconcile -------------------------------------------------------------

def test_clean_sample_reconciles_with_no_flags(data):
    estimate = finalize(estimate_from(data))
    assert estimate.flags == []
    assert estimate.needs_review is False


def test_misread_digit_is_caught_on_the_line_and_in_the_totals(data):
    estimate = estimate_from(data)
    estimate.line_items[1].rcv = Decimal("8166.45")  # 8616.45 with two digits swapped
    found = codes(reconcile(estimate))
    assert {"line_rcv_mismatch", "line_acv_mismatch", "rcv_total_mismatch"} <= found
    assert finalize(estimate).needs_review is True


def test_dropped_line_shows_up_as_totals_mismatch_and_a_numbering_gap(data):
    estimate = estimate_from(data)
    del estimate.line_items[3]
    found = codes(reconcile(estimate))
    assert {"rcv_total_mismatch", "acv_total_mismatch", "line_number_gap"} <= found


def test_duplicated_line_is_flagged(data):
    estimate = estimate_from(data)
    estimate.line_items.append(estimate.line_items[4].model_copy())
    assert "possible_duplicate" in codes(reconcile(estimate))


def test_net_claim_must_equal_acv_less_deductible(data):
    estimate = estimate_from(data)
    estimate.totals.net_claim += Decimal("500")
    assert "net_claim_mismatch" in codes(reconcile(estimate))


def test_depreciation_above_rcv_is_an_error():
    flags = reconcile(Estimate(source_file="x", page_count=1, model_used="t", line_items=[line(depreciation="900.00", acv="0")]))
    assert "depreciation_exceeds_rcv" in codes(flags)


def test_missing_totals_and_header_are_warnings_not_silence():
    found = codes(reconcile(Estimate(source_file="x", page_count=1, model_used="t", line_items=[line()])))
    assert {"missing_rcv_total", "missing_claim_number", "missing_date_of_loss"} <= found


def test_rounding_within_a_nickel_is_tolerated():
    assert reconcile(Estimate(source_file="x", page_count=1, model_used="t", header=Header(claim_number="1", date_of_loss="1/1/2026", insured_name="A"),
                              line_items=[line(rcv="764.50", acv="535.16")],
                              totals=Totals(rcv_total="764.50", depreciation_total="229.34", acv_total="535.16"))) == []


# --- grounding -------------------------------------------------------------

PAGE = "4. Drip edge 242.00 LF 3.12 9.44 764.48 229.34 535.14\n5. Ridge cap - composition shingles 64.00 LF 7.85 6.78 509.18"


def test_line_present_on_the_page_is_grounded():
    assert check_grounding([line()], {1: PAGE}) == []


def test_invented_line_is_flagged():
    fake = line(description="Ice and water barrier", rcv="1250.00", acv="1250.00")
    assert codes(check_grounding([fake], {1: PAGE})) == {"not_found_on_page"}


def test_real_description_with_a_wrong_amount_is_flagged():
    assert codes(check_grounding([line(rcv="784.48")], {1: PAGE})) == {"not_found_on_page"}


def test_amounts_printed_with_commas_still_match():
    big = line(description="Laminated comp shingle", rcv="8616.45")
    assert check_grounding([big], {1: "2. Laminated - comp. shingle rfg. 31.67 SQ 265.40 211.23 8,616.45"}) == []
