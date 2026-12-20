"""The trip conversation with a fake model: the model talks and picks tools; code produces every fact."""

from __future__ import annotations

import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from foglink.api.v2 import deps_for
from foglink.engine.timeutil import IST
from foglink.store.local import SqliteStore
from foglink.v2 import chat as C
from foglink.v2.assess import assess
from foglink.v2.model import Journey

sys.path.insert(0, str(Path(__file__).parent))
import test_v2_itinerary as itin


class FakeModel:
    def __init__(self, *responses: dict[str, Any]) -> None:
        self.responses = list(responses)
        self.seen: list[list[dict[str, Any]]] = []

    def converse(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        self.seen.append([dict(m) for m in messages])
        return self.responses.pop(0)


def tool_use(name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "stopReason": "tool_use",
        "usage": {"totalTokens": 300},
        "output": {
            "message": {
                "role": "assistant",
                "content": [
                    {"text": "<thinking>I should check the trip.</thinking>"},
                    {"toolUse": {"toolUseId": "t1", "name": name, "input": args or {}}},
                ],
            }
        },
    }


def say(text: str) -> dict[str, Any]:
    return {
        "stopReason": "end_turn",
        "usage": {"totalTokens": 120},
        "output": {"message": {"role": "assistant", "content": [{"text": text}]}},
    }


def setup(make_services: Callable[..., Any], lang: str = "en") -> tuple[Journey, Any, Any]:
    services = make_services(now=datetime(2027, 1, 8, 20, 0, tzinfo=IST), train_key="test-key")
    legs = [leg for leg in itin.parse(itin.ITINERARY).legs if getattr(leg, "date", "") == "2027-01-09"]
    journey = Journey(list(legs), 60, lang)  # type: ignore[arg-type]
    deps = deps_for(services, None)
    return journey, assess(journey, deps), deps


def test_tool_round_trip_grounded_reply_and_thinking_removed(make_services: Callable[..., Any]) -> None:
    journey, a, deps = setup(make_services)
    model = FakeModel(
        tool_use("get_trip_check"), say("<thinking>ok</thinking>11905 was cancelled on 3 of its last 14 recorded runs.")
    )
    r = C.chat(journey, a, deps, "en", [{"role": "user", "text": "Is my trip ok?"}], [model], None, "c1")
    assert r.readBy == "text-model" and r.reply == "11905 was cancelled on 3 of its last 14 recorded runs."
    assert "thinking" not in r.reply and len(r.suggestions) == 3


def test_ungrounded_number_is_rejected(make_services: Callable[..., Any]) -> None:
    journey, a, deps = setup(make_services)
    model = FakeModel(tool_use("get_trip_check"), say("11905 is usually 99 minutes late."))
    r = C.chat(journey, a, deps, "en", [{"role": "user", "text": "How late is 11905?"}], [model], None, "c1")
    assert r.readBy == "rules" and "99" not in r.reply


def test_off_topic_refusal_passes_through(make_services: Callable[..., Any]) -> None:
    journey, a, deps = setup(make_services)
    r = C.chat(
        journey,
        a,
        deps,
        "en",
        [{"role": "user", "text": "Write me a poem"}],
        [FakeModel(say("I can only help with this trip."))],
        None,
        "c1",
    )
    assert r.readBy == "text-model" and r.reply == "I can only help with this trip."


def test_no_model_answers_the_starters_from_code(make_services: Callable[..., Any]) -> None:
    journey, a, deps = setup(make_services)
    r = C.chat(journey, a, deps, "en", [{"role": "user", "text": "What if 11905 is cancelled?"}], [], None, "c1")
    assert r.readBy == "rules"
    assert "If it is cancelled: Full refund, processed automatically for e-tickets." in r.reply
    check = C.chat(journey, a, deps, "en", [{"role": "user", "text": "how is it looking"}], [], None, "c1")
    assert check.reply.startswith(a.verdict.headline)


def test_personal_details_never_reach_the_model(make_services: Callable[..., Any]) -> None:
    journey, a, deps = setup(make_services)
    model = FakeModel(say("I can only help with this trip."))
    # The remover catches labelled names, PNRs, phones and emails (a bare name inside a sentence is not detectable).
    text = "PNR 2345678901, Passenger: RAVI KUMAR, call 9812345678, ravi@example.com. Is 11905 safe?"
    C.chat(journey, a, deps, "en", [{"role": "user", "text": text}], [model], None, "c1")
    sent = str(model.seen[0])
    for secret in ("2345678901", "9812345678", "RAVI", "ravi@example.com"):
        assert secret not in sent


def test_hindi_fallback(make_services: Callable[..., Any]) -> None:
    journey, a, deps = setup(make_services, "hi")
    r = C.chat(journey, a, deps, "hi", [{"role": "user", "text": "अगर 11905 रद्द हो तो?"}], [], None, "c1")
    assert r.readBy == "rules" and "रद्द होने पर" in r.reply
    assert r.suggestions[0].startswith("क्या ")


def test_cap_reached_means_no_model_call(make_services: Callable[..., Any]) -> None:
    journey, a, deps = setup(make_services)
    budget = C.chat_budget(SqliteStore(":memory:"))
    budget.spend(budget.daily - 10, None)
    model = FakeModel(say("never used"))
    r = C.chat(journey, a, deps, "en", [{"role": "user", "text": "Is there a safer option?"}], [model], budget, "c1")
    assert r.readBy == "rules" and model.seen == []


def test_check_variant_diff_and_proposed_journey(make_services: Callable[..., Any]) -> None:
    import test_v2_engine as eng

    services = make_services(now=eng.NOW, train_key="test-key")
    deps = deps_for(services, None)
    journey = eng.journey(eng.MB_LKO)
    a = assess(journey, deps)
    tools = C.Tools(journey, a, deps, "en")
    new = {"mode": "train", "number": "12004", "date": "2026-12-19", "from": "NDLS", "to": "LKO"}
    swap = [{"legId": "l1", "with": [new]}]
    out = tools.run("check_variant", {"replace": swap})
    assert "error" not in out and out["changes"] and isinstance(out["verdict"], str)
    assert tools.proposed is not None and [getattr(x, "number", "") for x in tools.proposed.legs] == ["12004"]
    wrong = [{"legId": "l1", "with": [{"mode": "train", "number": "999", "date": "x"}]}]
    assert tools.run("check_variant", {"replace": wrong}) == {"error": "that option could not be checked"}


def test_grounding_rule() -> None:
    corpus = '{"depart": "2027-01-09T19:10:00+05:30", "text": "on time on 43 of 90"}'
    assert C.grounded("It leaves at 7:10 pm; on time on 43 of 90 runs.", corpus, {"AGC"})
    assert not C.grounded("It leaves at 8:10 pm.", corpus, {"AGC"})
    assert not C.grounded("From AGC.", corpus, {"AGC"})
    assert C.grounded("Two options; 1 change.", corpus, set())


def test_a_refusal_of_a_trip_question_is_answered_from_code(make_services: Callable[..., Any]) -> None:
    journey, a, deps = setup(make_services)
    model = FakeModel(say("I can only help with this trip."))
    r = C.chat(
        journey, a, deps, "en", [{"role": "user", "text": "Is there a safer train than 11905?"}], [model], None, "c1"
    )
    assert r.readBy == "rules" and r.reply != "I can only help with this trip."
