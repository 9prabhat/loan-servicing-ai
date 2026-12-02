"""The grounding gate: unsupported figures never reach the customer."""

from datetime import date

from core_backend.runtime.gate import SAFE_LINE, Facts, Gate, SentenceBuffer, find_dates


def facts():
    f = Facts()
    f.add_json({"emi": "₹22,093", "principal_outstanding": "22,33,948.45", "annual_rate": "8.75", "next_due_date": "5 Dec 2026",
                "valid_until": "2026-11-30", "note": "Payment of ₹22,093 dated 5 Oct was applied on 7 Oct."})
    f.add_date(date(2026, 11, 27))
    return f


def test_matching_and_rounded_figures_pass():
    g = Gate(facts())
    out = g.process(["Your next EMI of ₹22,093 is due on 5 December 2026.",
                     "You still owe about ₹22,33,948 in principal at 8.75%.",
                     "The quote is valid until 30 Nov, and today is 27 November."])
    assert g.refusals == 0 and len(out) == 3


def test_altered_or_missing_figure_is_replaced_and_rest_dropped():
    g = Gate(facts())
    out = g.process(["Your EMI is ₹22,093.", "You owe ₹21,00,000 in total.", "It is due on 5 Dec."])
    assert out == ["Your EMI is ₹22,093.", SAFE_LINE]
    assert g.refusals == 1 and g.refused


def test_wrong_date_and_rate_fail():
    assert Gate(facts()).process(["It is due on 6 Dec 2026."]) == [SAFE_LINE]
    assert Gate(facts()).process(["Your rate is 9.25%."]) == [SAFE_LINE]
    assert Gate(facts()).process(["Pay Rs. 500 now."]) == [SAFE_LINE]


def test_sentences_without_figures_pass():
    assert Gate(Facts()).process(["I can help with that.", "Which loan do you mean?"]) == ["I can help with that.", "Which loan do you mean?"]


def test_sentence_buffer_ignores_decimals_and_abbreviations():
    b = SentenceBuffer()
    out = b.feed("Your balance is ₹22,33,948.45 today. Pay Rs. 500 by 5 Dec. ")
    out += b.feed("Then you are done. Thanks")
    out += b.flush()
    assert out == ["Your balance is ₹22,33,948.45 today.", "Pay Rs. 500 by 5 Dec. Then you are done.", "Thanks"]


def test_newlines_split_list_items():
    b = SentenceBuffer()
    assert b.feed("Here it is:\n- Principal ₹100\n- Interest ₹5\n") == ["Here it is:", "- Principal ₹100", "- Interest ₹5"]


def test_date_formats():
    assert (5, 12, 2026) in find_dates("on 2026-12-05")
    assert (5, 12, None) in find_dates("on December 5th")
    assert (5, 12, 2026) in find_dates("on 05/12/2026")
    assert find_dates("you may pay later") == []


def test_email_addresses_must_come_from_a_tool():
    f = Facts()
    f.add_json({"email_masked": "p••••••••••a@example.com"})
    assert Gate(f).process(["I'll send it to p••••••••••a@example.com."])[0].startswith("I'll send")
    assert Gate(f).process(["I have it as priya.****@gmail.com."]) == [SAFE_LINE]
