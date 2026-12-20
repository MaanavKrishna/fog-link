"""The trip conversation: code reads the question and runs the tools; the model may only rephrase the code's
sentences. Real recorded RailRadar answers (Agra, Ambala, Chandigarh) and real data/out."""

from __future__ import annotations

import re
import sys
import unicodedata
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from foglink.api.v2 import deps_for
from foglink.data import DataSet
from foglink.engine.timeutil import IST
from foglink.store.local import SqliteStore
from foglink.v2 import chat as C
from foglink.v2.assess import assess
from foglink.v2.model import Journey
from foglink.v2.parse import parse_text

sys.path.insert(0, str(Path(__file__).parent))
import test_v2_itinerary as itin

DATA_OUT = Path(__file__).resolve().parents[2] / "data" / "out"


class Rephraser:
    """A fake model that answers with a fixed text, recording what it was sent."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.seen: list[Any] = []

    def converse(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        self.seen.append(messages)
        return {"stopReason": "end_turn", "output": {"message": {"content": [{"text": self.text}]}}}


@pytest.fixture
def trip(make_services: Callable[..., Any]) -> Any:
    if not (DATA_OUT / "stations.json").exists():
        pytest.skip("data/out not present")
    real = DataSet(DATA_OUT, Path(__file__).parent / "data")
    services = make_services(now=datetime(2026, 12, 20, 19, 0, tzinfo=IST), train_key="test-key")
    object.__setattr__(services, "data", real)
    legs = parse_text(itin.ITINERARY, itin.TODAY, real.stations, real.airports).legs
    deps = deps_for(services, None)

    def make(day: str = "2027-01-09", lang: str = "en") -> tuple[Journey, Any, Any]:
        journey = Journey([x for x in legs if getattr(x, "date", "") == day], 60, lang)  # type: ignore[arg-type]
        return journey, assess(journey, deps), deps

    return make


def ask(
    trip: Any,
    text: str,
    lang: str = "en",
    models: list[Any] | None = None,
    offer: Any = None,
    day: str = "2027-01-09",
    budget: Any = None,
) -> Any:
    journey, a, deps = trip(day, lang)
    messages = [{"role": "user", "text": text}]
    return C.chat(journey, a, deps, lang, messages, models or [], budget, "c1", offer)  # type: ignore[arg-type]


def test_1_no_option_reply_is_the_code_note_and_one_question(trip: Any) -> None:
    r = ask(trip, "is there a safer train than 11905?")
    assert r.readBy == "rules" and r.cards == []
    assert r.reply.startswith(
        "No better option found. The trains from Agra Cantonment toward Chandigarh Railway "
        "Station after 3:10 pm are 18237 at 4:20 pm, 11077 at 5:25 pm, 11905 at 7:10 pm, 11057 at 11:50 pm"
    )
    assert r.reply.endswith("It would open up if you could leave Agra Cantonment earlier or the next morning. Can you?")
    assert r.suggestions == [
        "What if I leave the next morning?",
        "What am I owed if it is cancelled?",
    ]


def test_2_next_morning_from_6_am_is_searched_with_those_constraints(trip: Any) -> None:
    """The pre-pass turns "from 6 am the next morning" into dayShift +1 and earliest 06:00 and runs the search itself.
    On the recorded runs we hold (records only for the first eight Ambala-Chandigarh trains of the day), no route
    holds within a six-hour wait, so the honest reply lists the trains seen after 06:00; live, the overlay reads the
    records of every candidate in one call."""
    r = ask(trip, "what if i could leave agra from 6 am the next morning instead")
    assert r.reply.startswith(
        "No better option found. The trains from Agra Cantonment toward Chandigarh Railway Station after 6 am are "
    )
    assert "4:20 pm" in r.reply  # the trains of the next day, after 6 am
    # The person already offered the next morning: the question moves on to the next real lever.
    assert "earlier or the next morning" not in r.reply
    assert r.reply.endswith("Shall I tell you what you are owed if it is cancelled?")


def test_2b_cards_carry_both_sides_and_an_offer(trip: Any) -> None:
    r = ask(trip, "what if my first flight is late?")
    assert r.cards and r.offer == r.cards[0].variant
    assert r.suggestions[0] == f"Check my trip with {r.cards[0].title}"


def test_3_first_flight_late_then_yes_runs_check_variant(trip: Any) -> None:
    r = ask(trip, "what if my first flight is late?")
    first = r.cards[0]
    assert first.title == "Flight 6E 6081 at 07:10"  # same airline first
    assert first.why == (
        "The change at Bengaluru becomes safe: 2 h 10 min to spare (2 h 55 min between flights), from 15 min to spare."
    )
    assert r.offer is not None
    yes = ask(trip, "yes check my trip with that", offer=r.offer)
    assert yes.proposedJourney is not None
    assert next(getattr(x, "number", "") for x in yes.proposedJourney.legs) == "6E 6081"
    assert yes.reply.startswith("Checked your trip with 6E 6081: ")


def test_4_a_leg_of_another_trip_is_answered_from_that_trip(make_services: Callable[..., Any]) -> None:
    from fastapi.testclient import TestClient

    from foglink.api.app import create_app
    from foglink.engine.contract import to_json

    if not (DATA_OUT / "stations.json").exists():
        pytest.skip("data/out not present")
    real = DataSet(DATA_OUT, Path(__file__).parent / "data")
    services = make_services(now=datetime(2026, 12, 20, 19, 0, tzinfo=IST), train_key="test-key")
    object.__setattr__(services, "data", real)
    legs = parse_text(itin.ITINERARY, itin.TODAY, real.stations, real.airports).legs
    journey = to_json(Journey(list(legs), 60, "en"))
    text = "my name is Rahul Sharma PNR 4521873690, will 12013 run?"
    r = TestClient(create_app(lambda: services)).post(
        "/api/v2/chat", json={"journey": journey, "tripIndex": 0, "messages": [{"role": "user", "text": text}]}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "12013 was cancelled on 1 of its last 15 recorded runs" in body["reply"]
    assert "I can only help" not in body["reply"] and "enquiry" not in body["reply"]
    assert "4521873690" not in r.text


def test_5_hindi_cancellation_rule_first_no_other_modes(trip: Any) -> None:
    r = ask(trip, "11905 cancel ho gayi to kya karu?", lang="hi")
    assert r.reply.startswith("रद्द होने पर: पूरा रिफ़ंड, ई-टिकट के लिए अपने आप प्रोसेस होता है (IRCTC")
    assert "बस" not in r.reply and "टैक्सी" not in r.reply


def test_6_off_topic_is_one_fixed_sentence(trip: Any) -> None:
    model = Rephraser("Try a poet!")
    r = ask(trip, "write me a poem about the sea", models=[model])
    assert r.reply == "I can only help with this trip." and model.seen == []


def test_personal_details_never_reach_the_model(trip: Any) -> None:
    model = Rephraser("ok")
    ask(trip, "PNR 2345678901, Passenger: RAVI KUMAR, call 9812345678. Is 11905 safe?", models=[model])
    sent = str(model.seen)
    for secret in ("2345678901", "9812345678", "RAVI"):
        assert secret not in sent


def test_cap_reached_means_no_model_call(trip: Any) -> None:
    journey, a, deps = trip()
    budget = C.chat_budget(SqliteStore(":memory:"))
    budget.spend(budget.daily - 10, None)
    model = Rephraser("never")
    r = C.chat(journey, a, deps, "en", [{"role": "user", "text": "is 11905 safe?"}], [model], budget, "c1")
    assert r.readBy == "rules" and model.seen == []


def test_read_turn_constraints() -> None:
    legs = itin.parse(itin.ITINERARY).legs
    t1 = C.read_turn("what if i could leave agra from 6 am the next morning instead", legs, None)
    assert t1.intent == "options" and t1.args == {"dayShift": 1, "earliestDepart": "06:00"}
    t2 = C.read_turn("kal subah 11905 ke bina change ke?", legs, None)
    assert t2.args.get("dayShift") == 1
    assert C.read_turn("yes please", legs, [{"legId": "l3", "with": []}]).intent == "variant"
    assert C.read_turn("12013 chalegi?", legs, None).intent == "record"


def test_grounding_rule() -> None:
    corpus = '{"depart": "2027-01-09T19:10:00+05:30", "text": "on time on 43 of 90"}'
    assert C.grounded("It leaves at 7:10 pm; on time on 43 of 90 runs.", corpus, {"AGC"})
    assert not C.grounded("It leaves at 8:10 pm.", corpus, {"AGC"})
    assert not C.grounded("From AGC.", corpus, {"AGC"})
    assert C.grounded("On 9 January it leaves at 7:10 pm.", corpus, set())  # day of 2027-01-09


def test_an_introduced_name_never_reaches_the_model(trip: Any) -> None:
    model = Rephraser("ok")
    ask(trip, "my name is Rahul Sharma PNR 4521873690, will 11905 run?", models=[model])
    sent = str(model.seen)
    assert "Rahul" not in sent and "Sharma" not in sent and "4521873690" not in sent


def test_one_change_waits_at_most_six_hours(trip: Any) -> None:
    from foglink.v2.options import CHANGE_MAX_WAIT_MINUTES

    r = ask(trip, "what if i could leave agra from 6 am the next morning instead")
    for card in r.cards:
        if len(card.legs) == 2:
            from foglink.engine.timeutil import parse_iso

            wait = (parse_iso(card.legs[1].depart) - parse_iso(card.legs[0].arrive)).total_seconds() / 60
            assert 60 <= wait <= CHANGE_MAX_WAIT_MINUTES + 300  # usual lateness of the first train may add to it


def test_a_reply_quoting_a_removed_detail_is_replaced(trip: Any) -> None:
    r = ask(trip, "my name is Rahul Sharma, will 11905 run?", models=[Rephraser("Hey [removed], 11905 runs.")])
    assert r.readBy == "rules" and "[removed]" not in r.reply


def test_without_changing_trains_is_direct_only(trip: Any) -> None:
    turn = C.read_turn("ok and without changing trains?", itin.parse(itin.ITINERARY).legs, None)
    assert turn.intent == "options" and turn.args == {"allowChange": False}
    r = ask(trip, "ok and without changing trains?")
    assert (
        r.reply.startswith("11905 is the only direct train from Agra Cantonment to Chandigarh Railway Station that day")
        and "one change" not in r.reply
    )


def test_fog_question_reuses_the_assessment_statement(trip: Any) -> None:
    journey, a, deps = trip("2027-01-17")
    q = [{"role": "user", "text": "how foggy is amritsar usually on the 17th morning"}]
    r = C.chat(journey, a, deps, "en", q, [], None, "c1")
    page = next(x.text for x in a.risks or [] if x.legId == "l5" and x.kind == "flight-fog")
    assert r.reply.startswith(page)  # the same words as the answer page, not a second figure
    assert "6E 584 leaves there at 8:50 am." in r.reply and "CAT III" in r.reply


def test_fog_about_a_place_no_leg_touches_names_no_leg(trip: Any) -> None:
    r = ask(trip, "how foggy is amritsar usually on the 17th morning")  # trip 1 never goes to Amritsar
    assert "11905" not in r.reply and "Amritsar" in r.reply


def test_every_closing_question_is_answerable_by_yes(trip: Any) -> None:
    first = ask(trip, "what if i could leave agra from 6 am the next morning instead")
    assert first.offer == {"kind": "question", "action": "cancel", "legId": "l3", "args": {}}
    yes = ask(trip, "yes", offer=first.offer)
    assert yes.reply.startswith("If it is cancelled: full refund, processed automatically for e-tickets (IRCTC")
    check = ask(trip, "is my trip ok?")
    assert check.offer is not None and check.offer["action"] == "options"


def test_handover_and_compare_intents(trip: Any) -> None:
    r = ask(trip, "how much time do i have in agra between the flight and the train")
    # The recordings hold no 11905 timetable, so this change is unknown here; live it reads
    # "4 h 20 min at Agra between 6E 941 and 11905; the change is safe. That includes 45 min to get to ...".
    assert r.reply.startswith("The time at Agra between 6E 941 and 11905 cannot be worked out yet")
    from foglink.v2.model import Handover, MinutesRange

    journey, a, deps = trip()
    a.handovers = [Handover("l2", "l3", "safe", MinutesRange(200, 215, 260), 30, "handover-safe", "", 45)]
    tools = C.Tools(journey, a, deps, "en")
    tools.last_user = "how much time in agra"
    assert C.handover_answer(tools, "en") == [
        "4 h 20 min at Agra between 6E 941 and 11905; the change is safe.",
        "That includes 45 min to get to Agra Cantonment.",
    ]
    journey, a, deps = trip()
    full_trips = [  # stand-in summaries shaped like the assessment's
        type("T", (), {"index": 1, "verdict": type("V", (), {"headline": "One serious risk.", "level": "high"})()})(),
        type("T", (), {"index": 2, "verdict": type("V", (), {"headline": "Looks steady.", "level": "low"})()})(),
    ]
    q = [{"role": "user", "text": "which is riskier, my first day or my last day?"}]
    c = C.chat(journey, a, deps, "en", q, [], None, "c1", None, full_trips)
    assert c.reply == "Trip 1: One serious risk. Trip 2: Looks steady. The riskiest is trip 1."


def test_hindi_times_read_naturally(trip: Any) -> None:
    r = ask(trip, "क्या 11905 से बेहतर ट्रेन है?", lang="hi")
    assert "दोपहर 3:10 के बाद" in r.reply and " at " not in r.reply


def test_model_reply_must_keep_the_must_say_numbers(trip: Any) -> None:
    q = "if my first flight is late, what would you do?"
    vague = ask(trip, q, models=[Rephraser("Take an earlier flight. Seats and fares not checked.")])
    assert vague.readBy == "rules"
    good = (
        "The change from 6E 6815 to 6E 941 is tight. "
        "You could take Flight 6E 6081 at 7:10 am: the change at Bengaluru becomes safe with 2 h 10 min to "
        "spare (2 h 55 min between flights), from 15 min to spare, "
        "and you leave 1 h 45 min earlier. Seats and fares not checked. Shall I check your whole trip with it?"
    )
    kept = ask(trip, q, models=[Rephraser(good)])
    assert kept.readBy == "text-model" and kept.reply == good
    no_note = ask(trip, q, models=[Rephraser(good.replace(" Seats and fares not checked.", ""))])
    assert no_note.readBy == "rules"  # an English option reply must say seats and fares were not checked


def test_open_questions_answered_from_the_brief(trip: Any) -> None:
    grounded_text = "Your tightest point is the change at Bengaluru: 6E 6815 to 6E 941."
    r = ask(trip, "what should I watch out for at Bengaluru?", models=[Rephraser(grounded_text)])
    assert r.readBy == "text-model" and r.reply == grounded_text
    made_up = ask(trip, "what should I watch out for at Bengaluru?", models=[Rephraser("Gate 14 closes at 9:05 am.")])
    assert made_up.readBy == "rules"


def test_markdown_and_reasoning_are_removed() -> None:
    class Ergo:
        def converse(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
            return {
                "usage": {"totalTokens": 1100},
                "output": {
                    "message": {
                        "content": [
                            {"reasoningContent": {"reasoningText": {"text": "secret steps"}}},
                            {"text": "Your **first day** is riskier. The brief does not say more."},
                        ]
                    }
                },
            }

    text, used = C.write_reply(Ergo(), "brief", [], "", [{"role": "user", "content": [{"text": "q"}]}])
    assert text == "Your first day is riskier. Your plan does not say more." and used == 1100

    class Empty:
        def converse(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
            return {"stopReason": "max_tokens", "output": {"message": {"content": [{"reasoningContent": {}}]}}}

    assert C.write_reply(Empty(), "b", [], "", [{"role": "user", "content": [{"text": "q"}]}])[0] is None


def test_models_from_env_order() -> None:
    models = C.chat_models_from_env(
        {
            "BEDROCK_CHAT_MODEL_ID": "global.amazon.ergo-1.0",
            "BEDROCK_CHAT_FALLBACK_MODEL_ID": "apac.amazon.nova-pro-v1:0",
            "BEDROCK_MODEL_ID": "apac.amazon.nova-lite-v1:0",
        }
    )
    assert [m.model_id for m in models] == ["global.amazon.ergo-1.0", "apac.amazon.nova-pro-v1:0"]  # type: ignore[attr-defined]


def test_no_lever_the_code_cannot_evaluate(trip: Any) -> None:
    r = ask(trip, "is there a safer train than 11905 from 6 am the next morning?")
    assert "earlier flight" not in r.reply.lower() and "earlier flight" not in " ".join(r.suggestions).lower()
    assert isinstance(r.offer, dict) and r.offer["action"] == "cancel"


def test_missed_flight_is_answered_like_a_late_one(trip: Any) -> None:
    late = ask(trip, "what if my first flight is late?")
    for q in ("agar bengaluru wali flight chhoot gayi to kya hoga", "what if I miss the Bengaluru flight?"):
        r = ask(trip, q)
        assert r.cards and r.cards[0].title == late.cards[0].title and "tight" in r.reply, q


def test_code_settles_the_common_taps_and_the_model_answers_advice(trip: Any) -> None:
    model = Rephraser("Your tightest point is the change at Bengaluru: 6E 6815 to 6E 941.")
    for q in ("is there a safer train than 11905?", "what if my first flight is late?", "what if 11905 is cancelled?"):
        r = ask(trip, q, models=[model])
        assert r.readBy == "rules", q
    assert not model.seen  # no model call for a tap code settles
    r = ask(trip, "honestly should i be worried about this trip?", models=[model])
    assert r.readBy == "text-model" and model.seen


def test_a_slow_model_goes_straight_to_the_code_reply(trip: Any) -> None:
    class ReadTimeoutError(Exception):
        pass

    class Slow:
        def converse(self, *a: Any) -> dict[str, Any]:
            raise ReadTimeoutError("slow")

    class Broken:
        def converse(self, *a: Any) -> dict[str, Any]:
            raise RuntimeError("unavailable")

    after = Rephraser("Your tightest point is the change at Bengaluru: 6E 6815 to 6E 941.")
    q = "what should I watch out for at Bengaluru?"
    assert ask(trip, q, models=[Slow(), after]).readBy == "rules" and not after.seen
    assert ask(trip, q, models=[Broken(), after]).readBy == "text-model"


def test_cap_reached_is_said(trip: Any) -> None:
    class Spent:
        def __init__(self, day_left: int) -> None:
            self.day_left = day_left

        def remaining(self, client: str | None = None) -> int:
            return self.day_left if client is None else 0

    model = Rephraser("x")
    r = ask(trip, "what should I watch out for at Bengaluru?", models=[model], budget=Spent(100_000))
    assert r.readBy == "rules" and r.capReached == "visitor" and not model.seen
    assert ask(trip, "what should I watch out for at Bengaluru?", models=[model], budget=Spent(0)).capReached == "daily"


def test_text_model_allowances() -> None:
    from foglink.v2 import textread

    assert (textread.DAILY_TOKENS, textread.MONTHLY_TOKENS, textread.PER_CLIENT_DAILY_TOKENS) == (
        1_000_000,
        12_000_000,
        20_000,
    )
    assert C.CHAT_PER_CLIENT_DAILY_TOKENS == 80_000
    assert textread.MONTHLY_TOKENS >= 12 * textread.DAILY_TOKENS  # the month never bites before the day


def test_brief_names_legs_and_leaks_are_rejected(trip: Any) -> None:
    journey, a, deps = trip("2027-01-09", "en")
    b = C.brief(journey, a, a.trips, C.Tools(journey, a, deps, "en").names, "en")
    assert not re.search(r"\bl\d+\b", b) and "6E 6815" in b
    q = "honestly what would you change first?"
    assert ask(trip, q, models=[Rephraser("I'd first move l1 to 6E 6081 at 07:10.")]).readBy == "rules"
    assert (
        ask(trip, q, models=[Rephraser("The brief has no more on 11905.")]).reply == "Your plan has no more on 11905."
    )
    assert ask(trip, q, models=[Rephraser("Per my brief, 11905 is weak.")]).readBy == "rules"


def test_offer_survives_an_open_turn_and_is_rebuilt_when_lost(trip: Any) -> None:
    journey, a, deps = trip("2027-01-09", "en")
    first = ask(trip, "what if my first flight is late?")
    assert isinstance(first.offer, list)
    why = C.chat(
        journey,
        a,
        deps,
        "en",
        [{"role": "user", "text": "why is that one better?"}],
        [Rephraser("It gives you 2 h 55 min at Bengaluru instead of 1 h 0 min.")],
        None,
        "c1",
        first.offer,
    )
    assert why.readBy == "text-model" and why.offer == first.offer
    history = [
        {"role": "user", "text": "what if my first flight is late?"},
        {"role": "assistant", "text": first.reply},
        {"role": "user", "text": "why is that one better?"},
        {"role": "assistant", "text": "It gives more time."},
        {"role": "user", "text": "yes check my trip with that"},
    ]
    lost = C.chat(journey, a, deps, "en", history, [], None, "c1", None)
    assert lost.reply.startswith("Checked your trip with 6E 6081")


def test_rule_sentence_and_joins_read_cleanly(trip: Any) -> None:
    r = ask(trip, "what if 11905 is cancelled?")
    assert r.reply.startswith(
        "If it is cancelled: full refund, processed automatically for e-tickets (IRCTC, Refund Rules and TDR Filing, "
        "file dated 19 Jan 2026). "
    )
    assert "))" not in r.reply and "2026) No" not in r.reply
    hi = ask(trip, "अगर 11905 रद्द हो जाए तो?", lang="hi")
    assert "))" not in hi.reply and "2026)।" in hi.reply
    assert C.join_sentences(["Tight", "Is it?", "Done."], "en") == "Tight. Is it? Done."
    for q in ("how foggy is agra on the 9th", "what if my first flight is late?", "how much time do i have in agra"):
        text = ask(trip, q).reply
        assert not re.search(r"[a-z0-9)]\s+(?:No|Best|Shall|The change|Fog|Amritsar|Leave)\b", text), (q, text)


def test_clock_12_never_reads_a_time_twice() -> None:
    from foglink.v2.text import clock_12

    once = clock_12("11057 (23:50), 18237 (16:20), 6E 6081 (07:10)", "hi")
    assert once == "11057 (रात 11:50), 18237 (शाम 4:20), 6E 6081 (सुबह 7:10)"
    assert clock_12(once, "hi") == once
    assert clock_12(clock_12("at 23:50", "en"), "en") == "at 11:50 pm"


TWINS = [
    ("What if my first flight is late?", "अगर मेरी पहली उड़ान लेट हो तो?"),
    ("What if my first flight is late?", "अगर मेरी पहली फ़्लाइट देर से हो तो?"),
    ("What if my first flight is late?", "agar meri pehli flight late ho to?"),
    ("What if my first flight is late?", "pehli udaan mein deri ho gayi to?"),
    ("What if I miss the Bengaluru flight?", "agar bengaluru wali flight chhoot gayi to kya hoga"),
    ("What if I miss the Bengaluru flight?", "अगर बेंगलुरु वाली फ़्लाइट छूट गई तो?"),
    ("What if 11905 is cancelled?", "अगर 11905 रद्द हो तो?"),
    ("What if 11905 is cancelled?", "11905 cancel ho gayi to kya karu?"),
    ("What if 11905 is cancelled?", "11905 radd ho jaye to?"),
    ("What am I owed if it is cancelled?", "रद्द होने पर मुझे क्या मिलेगा?"),
    ("What am I owed if it is cancelled?", "क्या मुझे रिफ़ंड मिलेगा?"),
    ("What am I owed if it is cancelled?", "paisa wapas milega kya?"),
    ("Is there a safer option than 11905?", "क्या 11905 से सुरक्षित विकल्प है?"),
    ("Is there a safer option than 11905?", "11905 se behtar vikalp hai kya?"),
    ("Is there a safer option than 11905?", "कोई बेहतर ट्रेन है?"),
    ("What if I leave the next morning?", "अगर मैं अगली सुबह निकलूँ तो?"),
    ("What if I leave the next morning?", "agli subah nikloon to?"),
    ("What if I leave a day earlier?", "अगर मैं एक दिन पहले निकलूँ तो?"),
    ("What if I leave a day earlier?", "ek din pehle nikle to?"),
    ("How foggy is Agra?", "आगरा में कोहरा कितना होता है?"),
    ("How foggy is Agra?", "agra mein dhund kitni hoti hai?"),
    ("How much time do I have in Agra?", "आगरा में मेरे पास कितना समय है?"),
    ("How much time do I have in Agra?", "agra mein kitna time milega?"),
    ("How much time do I have in Agra?", "आगरा में कितनी देर रुकना है?"),
    ("Which is riskier, my first day or my last day?", "पहला दिन या आखिरी दिन, किसमें ज़्यादा जोखिम है?"),
    ("Which is riskier, my first day or my last day?", "kaunsa din zyada risky hai?"),
]


@pytest.mark.parametrize(("english", "other"), TWINS)
def test_hindi_and_hinglish_read_like_their_english_twin(trip: Any, english: str, other: str) -> None:
    if "miss" in english:  # a missed connection is read with the trip's places, in chat()
        en, hi = ask(trip, english), ask(trip, other)
        assert hi.cards and en.cards and hi.cards[0].title == en.cards[0].title, other
        return
    journey, _, _ = trip("2027-01-09", "en")
    a, b = C.read_turn(english, journey.legs, None), C.read_turn(other, journey.legs, None)
    assert b.intent == a.intent and b.intent not in ("open", "off-topic"), (other, a, b)
    assert (b.leg.id if b.leg else None) == (a.leg.id if a.leg else None) or a.intent in ("handover", "compare")
    assert b.args.get("dayShift") == a.args.get("dayShift")


def test_devanagari_late_flight_gets_the_card_in_hindi(trip: Any) -> None:
    r = ask(trip, "अगर मेरी पहली उड़ान लेट हो तो?", lang="hi")
    assert r.readBy == "rules" and r.cards and r.cards[0].title.endswith("6E 6081") and isinstance(r.offer, list)


def test_model_time_per_turn_is_bounded(trip: Any, monkeypatch: Any) -> None:
    import time as _time

    monkeypatch.setattr(C, "CHAT_MODEL_SECONDS", 0.5)

    class Hang:
        def converse(self, *a: Any) -> dict[str, Any]:
            _time.sleep(2)
            return {"output": {"message": {"content": [{"text": "late answer"}]}}}

    after = Rephraser("Your tightest point is the change at Bengaluru: 6E 6815 to 6E 941.")
    started = _time.monotonic()
    r = ask(trip, "what should I watch out for at Bengaluru?", models=[Hang(), after])
    assert r.readBy == "rules" and _time.monotonic() - started < 1.8 and not after.seen


YES_WORDS = ["हाँ", "हां", "जी हाँ", "हाँ जी", "haan", "ha", "ji", "ठीक है", "कर दो"]
NO_WORDS = ["नहीं", "नही", "मत करो"]


@pytest.mark.parametrize("word", YES_WORDS + NO_WORDS)
@pytest.mark.parametrize("tail", ["", ", इससे मेरी यात्रा जाँचिए", " please"])
def test_hindi_yes_and_no(word: str, tail: str) -> None:
    text = word + tail
    is_yes = bool(C.YES_RE.search(unicodedata.normalize("NFC", text))) and not C.NO_RE.search(text)
    assert is_yes == (word in YES_WORDS), text


def test_hindi_yes_answers_the_offer(trip: Any) -> None:
    first = ask(trip, "what if my first flight is late?")
    r = ask(trip, "हाँ, इससे मेरी यात्रा जाँचिए", offer=first.offer)
    assert r.reply.startswith("Checked your trip with 6E 6081")
    assert not ask(trip, "नहीं", offer=first.offer).reply.startswith("Checked your trip")
