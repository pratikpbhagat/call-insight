import json

import pytest
from prompts import parse_and_validate


def test_parses_clean_json_response():
    raw = json.dumps(
        {
            "category": "maintenance",
            "urgency_flags": ["maintenance_emergency"],
            "summary_text": "Tenant reported a burst pipe in unit 4B.",
            "action_items": ["Dispatch plumber today"],
        }
    )
    result = parse_and_validate(raw)
    assert result["category"] == "maintenance"
    assert result["urgency_flags"] == ["maintenance_emergency"]


def test_strips_markdown_code_fence():
    raw = "```json\n" + json.dumps(
        {"category": "other", "urgency_flags": [], "summary_text": "hi", "action_items": []}
    ) + "\n```"
    result = parse_and_validate(raw)
    assert result["category"] == "other"


def test_rejects_unknown_category():
    raw = json.dumps(
        {"category": "not_a_real_category", "urgency_flags": [], "summary_text": "x", "action_items": []}
    )
    with pytest.raises(ValueError):
        parse_and_validate(raw)


def test_rejects_unknown_urgency_flag():
    raw = json.dumps(
        {"category": "other", "urgency_flags": ["made_up_flag"], "summary_text": "x", "action_items": []}
    )
    with pytest.raises(ValueError):
        parse_and_validate(raw)


def test_defaults_missing_action_items_to_empty_list():
    raw = json.dumps({"category": "other", "urgency_flags": [], "summary_text": "x"})
    result = parse_and_validate(raw)
    assert result["action_items"] == []
