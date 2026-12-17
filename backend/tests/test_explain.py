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


def rule(rule_id: str, mode: Mode, settled: bool, situation: str) -> Rule:
    status: Literal["settled", "unsettled"] = "settled" if settled else "unsettled"
    return Rule(rule_id, mode, situation, "entitlement text", "action text", Deadline("none"), status, "quote", SOURCE)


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
        Right(rule("train-late-3h", "train", False, "Train runs more than 3 hours late."), "if-it-happens", None),
        Right(rule("flight-cancel", "flight", True, "Airline cancels your flight."), "if-it-happens", None),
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


def test_english_template() -> None:
    assert render_template(assessment(), "en") == "\n".join(
        [
            "Tight: 12004 can run only 30 min late before 6E 2135 is at risk.",
            "Connections:",
            "- 12004 to 6E 2135: tight, 30 min to spare.",
            "Fog at departure:",
            "- 12004 from LKO at 06:10: dense fog.",
            "- 6E 2135 from DEL at 14:30: no forecast.",
            "Do next:",
            "1. Keep a backup for 6E 2135 (by 14:30).",
            "2. Dense forecast at LKO around your departure (06:10 IST) (by 06:10).",
            "3. Check live running status.",
            "Rights to check:",
            "- Train runs more than 3 hours late: not settled, confirm on IRCTC.",
        ]
    )


def test_hindi_template() -> None:
    text = render_template(assessment(), "hi")
    assert text.splitlines()[:6] == [
        "कुल मिलाकर: समय कम है।",
        "कनेक्शन:",
        "- 12004 से 6E 2135: समय कम है, 30 मिनट बचे हैं।",
        "रवाना होते समय कोहरा:",
        "- 12004 (LKO, 06:10): घना कोहरा।",
        "- 6E 2135 (DEL, 14:30): पूर्वानुमान नहीं मिला।",
    ]
    assert "1. Keep a backup for 6E 2135 (14:30 तक)।" in text
    assert "IRCTC पर पुष्टि करें" in text
    assert "Airline cancels" not in text  # settled rights are not listed


def test_risky_connection_shows_minutes_short_and_unknown_buffer() -> None:
    connections = [
        Connection("leg-1", "leg-2", "risky", 90, 120, []),
        Connection("leg-1", "leg-2", "unknown", None, 120, []),
    ]
    text = render_template(assessment(connections=connections), "en")
    assert "- 12004 to 6E 2135: risky, 30 min short." in text
    assert "- 12004 to 6E 2135: not known yet, spare time not known." in text
    hindi = render_template(assessment(connections=connections), "hi")
    assert "30 मिनट कम हैं" in hindi


def test_empty_sections_are_left_out() -> None:
    text = render_template(assessment(connections=[], actions=[], rights=[]), "en")
    assert "Connections:" not in text
    assert "Do next:" not in text
    assert "Rights to check:" not in text


def test_only_the_top_three_actions_are_listed() -> None:
    assert "fourth" not in render_template(assessment(), "en")


def test_unsettled_flight_right_points_to_the_airline() -> None:
    rights = [Right(rule("x", "flight", False, "A flight rule in dispute."), "now", None)]
    assert "- A flight rule in dispute: not settled, confirm with the airline." in render_template(
        assessment(rights=rights), "en"
    )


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
    model = FakeModel(template.replace("30 मिनट", "३० मिनट"))  # same number, but a fact line was rewritten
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
