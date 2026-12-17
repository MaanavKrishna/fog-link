"""Tests for the trip summary and the text model clients' configuration.

Assessments are built by hand from the contract dataclasses; the values are illustrative, made up for the tests.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from dataclasses import replace
from typing import Any, Literal

import pytest

from foglink.adapters.explain import explain, is_faithful, render_template
from foglink.adapters.llm import BedrockTextModel, StrandsTextModel, text_model_from_env
from foglink.engine.contract import (
    Action,
    Connection,
    Deadline,
    FogBand,
    FogExposure,
    Headline,
    Lang,
    Leg,
    LegExposure,
    Mode,
    Right,
    Rule,
    SourceRef,
    TripAssessment,
)

SOURCE = SourceRef("test-source", "Test source", "https://example.invalid/rules", "schedule")


def leg(leg_id: str, mode: Mode, number: str, origin: str, dep: str) -> Leg:
    return Leg(leg_id, mode, number, origin, "DEL", dep, "")


def exposure(leg_id: str, band: FogBand | None) -> LegExposure:
    return LegExposure(leg_id, FogExposure(40, None, None, band, None, []))


def rule(
    rule_id: str, mode: Mode, settled: bool, situation: str, action: str = "Action text.", trigger: Any = None
) -> Rule:
    status: Literal["settled", "unsettled"] = "settled" if settled else "unsettled"
    return Rule(
        rule_id, mode, situation, "entitlement text", action, Deadline("none"), status, "quote", SOURCE, trigger=trigger
    )


def action(action_id: str, title: str, deadline: str | None) -> Action:
    return Action(action_id, title, "detail", deadline, "soon")


BASE = TripAssessment(
    generatedAt="2026-12-18T20:00:00+05:30",
    legs=[
        leg("leg-1", "train", "12004", "LKO", "2026-12-19T06:10:00+05:30"),
        leg("leg-2", "flight", "6E 2135", "DEL", "2026-12-19T14:30:00+05:30"),
    ],
    statuses=[],
    exposures=[exposure("leg-1", "dense"), exposure("leg-2", None)],
    fog=[],
    connections=[Connection("leg-1", "leg-2", "tight", 150, 120, [])],
    headline=Headline("tight", "Tight: 12004 can run only 30 min late before 6E 2135 is at risk."),
    actions=[
        action("a1", "Keep a backup for 6E 2135", "2026-12-19T14:30:00+05:30"),
        action("a2", "Dense forecast at LKO around your departure (06:10 IST)", "2026-12-19T06:10:00+05:30"),
        action("a3", "Check live running status.", None),
        action("a4", "A fourth action that is not shown", "2026-12-19T09:00:00+05:30"),
    ],
    rights=[
        Right(
            rule(
                "train-late-3h", "train", False, "Train late.", "File the TDR before departure.", "train-late-over-3h"
            ),
            "if-it-happens",
            None,
        ),
        Right(
            rule("flight-cancel", "flight", True, "Airline cancels.", "Ask for a refund.", "flight-cancelled"),
            "if-it-happens",
            None,
        ),
        Right(
            rule("cancel-own", "train", True, "You cancel.", "Cancel online.", "user-cancels"), "if-it-happens", None
        ),
    ],
    alternatives=[],
    sources=[SOURCE],
)


def assessment(**overrides: Any) -> TripAssessment:
    return replace(BASE, **overrides)


class FakeModel:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.system = ""
        self.prompt = ""

    def complete(self, system: str, prompt: str) -> str:
        self.system, self.prompt = system, prompt
        return self.answer


class BrokenModel:
    def complete(self, system: str, prompt: str) -> str:
        raise TimeoutError("model did not answer")


# ---------------------------------------------------------------- template


def test_english_template_leads_with_verdict_and_one_thing_to_do() -> None:
    assert render_template(assessment(), "en") == "\n".join(
        [
            "Tight: 12004 can run only 30 min late before 6E 2135 is at risk.",
            "Do this: Keep a backup for 6E 2135 by 14:30.",
            "12004: LKO 06:10 dense fog; DEL --:-- no forecast.",
            "6E 2135: DEL 14:30 no forecast; DEL --:-- no forecast.",
            "Your rights:",
            "- File the TDR before departure.",
            "Part of this is not settled in the official rules: confirm on IRCTC.",
        ]
    )


def test_hindi_template() -> None:
    text = render_template(assessment(headline=Headline("tight", "समय कम: परीक्षण।")), "hi")
    assert text.splitlines()[:3] == [
        "समय कम: परीक्षण।",
        "यह करें: Keep a backup for 6E 2135 (14:30 तक)।",
        "12004: LKO 06:10 घना कोहरा; DEL --:-- पूर्वानुमान नहीं।",
    ]
    assert text.count("IRCTC पर पुष्टि करें") == 1


def test_short_enough() -> None:
    assert len(render_template(assessment(), "en").split()) <= 90


def test_rights_now_first_then_one_step_away_never_own_cancellation() -> None:
    now = Right(rule("meals", "flight", True, "Delay.", "Ask for meals.", "flight-delayed-2h"), "now", None)
    text = render_template(assessment(rights=[*BASE.rights, now]), "en")
    assert text.index("Ask for meals.") < text.index("File the TDR before departure.")
    assert "Cancel online" not in text and "Ask for a refund" not in text  # not one step away from a delay


def test_no_pressure_means_no_rights_listed() -> None:
    calm = assessment(
        connections=[Connection("leg-1", "leg-2", "safe", 300, 120, [])],
        exposures=[exposure("leg-1", "clear"), exposure("leg-2", None)],
    )
    assert "Your rights" not in render_template(calm, "en")


def test_unsettled_is_said_once_even_with_two_rules() -> None:
    rights = [
        Right(rule("a", "train", False, "A.", "Do A.", "train-late-over-3h"), "now", None),
        Right(rule("b", "train", False, "B.", "Do B.", "train-missed-connection"), "now", None),
    ]
    assert render_template(assessment(rights=rights), "en").count("confirm on IRCTC") == 1


def test_unsettled_flight_right_points_to_the_airline() -> None:
    rights = [Right(rule("x", "flight", False, "In dispute.", "Ask the airline.", "flight-delayed-2h"), "now", None)]
    assert "confirm with the airline" in render_template(assessment(rights=rights), "en")


def test_empty_sections_are_left_out() -> None:
    text = render_template(assessment(actions=[], rights=[]), "en")
    assert "Do this" not in text and "Your rights" not in text


# ---------------------------------------------------------------- text model rephrasing


def test_no_model_uses_the_template() -> None:
    result = explain(assessment(), "en", None)
    assert result.generatedBy == "template"
    assert result.text == render_template(assessment(), "en")


def test_faithful_rephrasing_is_used() -> None:
    template = render_template(assessment(), "en")
    rephrased = template.replace("Do next:", "What to do now:")
    model = FakeModel(rephrased + "\n")
    result = explain(assessment(), "en", model)
    assert result.generatedBy == "model"
    assert result.text == rephrased
    assert model.prompt == template
    assert "English" in model.system


def test_fact_lines_must_survive_word_for_word() -> None:
    template = render_template(assessment(), "hi")
    model = FakeModel(template.replace("06:10", "०६:१०"))  # same numbers, but a fact line was rewritten
    result = explain(assessment(), "hi", model)
    assert result.generatedBy == "template"
    assert "Devanagari" in model.system


@pytest.mark.parametrize(
    ("lang", "edit"),
    [
        ("en", lambda t: t + "\nAllow 45 extra minutes."),
        ("hi", lambda t: t + "\nरिफ़ंड ७ दिन में।"),
        ("en", lambda t: t.replace("06:10", "06:40")),
        ("en", lambda t: t.replace("6E 2135", "the flight")),
        ("en", lambda t: "   "),
        ("en", lambda t: t + "\n" + t + "\n" + t),
    ],
    ids=["adds-number", "adds-devanagari-number", "changes-time", "drops-number", "empty", "too-long"],
)
def test_unfaithful_rephrasing_falls_back_to_template(lang: Lang, edit: Callable[[str], str]) -> None:
    template = render_template(assessment(), lang)
    result = explain(assessment(), lang, FakeModel(edit(template)))
    assert result.generatedBy == "template"
    assert result.text == template


def test_failing_model_falls_back_to_template() -> None:
    result = explain(assessment(), "hi", BrokenModel())
    assert result.generatedBy == "template"


def test_only_lines_without_facts_may_be_reworded() -> None:
    template = "Overall: tight.\nConnections:\n- 12004 to 6E 2135: 30 min to spare."
    assert is_faithful("In short: tight.\nYour connections:\n- 12004 to 6E 2135: 30 min to spare.", template)
    assert not is_faithful("Overall: tight.\nConnections:\n- 12004 to 6E 2135: 30 min short.", template)
    assert not is_faithful("Overall: safe.\nConnections:\n- 12004 to 6E 2135: 30 min to spare.", template)


# ---------------------------------------------------------------- client configuration (no network)


def test_no_model_without_model_id() -> None:
    assert text_model_from_env({}) is None
    assert text_model_from_env({"BEDROCK_MODEL_ID": "  "}) is None


def test_bedrock_client_when_strands_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    model = text_model_from_env({"BEDROCK_MODEL_ID": "test-model"})
    assert model == BedrockTextModel("test-model", "ap-south-1")


def test_strands_preferred_when_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = importlib.util.find_spec("json")
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: spec if name == "strands" else None)
    model = text_model_from_env({"BEDROCK_MODEL_ID": "test-model", "AWS_REGION": "us-east-1"})
    assert model == StrandsTextModel("test-model", "us-east-1")


def test_swapped_numbers_are_rejected() -> None:
    from foglink.adapters.explain import is_faithful

    template = "Arrives 06:10, 45 min to spare."
    assert is_faithful(template, template)
    assert not is_faithful("Arrives 06:45, 10 min to spare.", template)
