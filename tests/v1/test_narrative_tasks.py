"""Typed narrative tasks keep structured decisions separate from draft text."""

import json

import pytest

from storyos_v1.ai.narrative_tasks import (
    build_draft_request,
    build_direction_request,
    validate_direction_output,
    validate_draft_output,
)
from storyos_v1.ai.provider import FakeProvider, InvalidModelOutput


def context_fixture():
    return {"manifest": {"chapter_id": "chapter-1", "threads": []}, "model_input": "chapter context", "allowed_entity_ids": ["entity-hero"]}


def card_fixture():
    return {"cards": [{"type": "event", "title": "External event", "instruction": "Interrupt the plan."}]}


def test_direction_request_requires_cards_and_returns_three_distinct_options():
    request = build_direction_request(context_fixture(), card_fixture(), option_count=3)
    assert request.output_mode == "json"
    output = validate_direction_output(
        json.loads(
            json.dumps(
                {
                    "options": [
                        {"title": "A", "logline": "A", "beats": [], "character_impacts": [], "thread_impacts": [], "risks": [], "canon_proposals": [], "next_hook": ""},
                        {"title": "B", "logline": "B", "beats": [], "character_impacts": [], "thread_impacts": [], "risks": [], "canon_proposals": [], "next_hook": ""},
                        {"title": "C", "logline": "C", "beats": [], "character_impacts": [], "thread_impacts": [], "risks": [], "canon_proposals": [], "next_hook": ""},
                    ]
                }
            )
        )
    )
    assert len(output["options"]) == 3
    assert len({item["title"] for item in output["options"]}) == 3


def test_draft_request_accepts_plain_text_without_json_parsing():
    result = FakeProvider("The sealed letter opens.\n").generate(build_draft_request(context_fixture(), {"beats": ["open the letter"]}))
    assert validate_draft_output(result) == "The sealed letter opens.\n"


def test_invalid_entity_reference_is_rejected():
    with pytest.raises(InvalidModelOutput):
        validate_direction_output({"options": [{"title": "Bad", "character_impacts": [{"entity_id": "missing"}]}]})
