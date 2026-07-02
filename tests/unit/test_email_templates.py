import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load(module_name: str, file_path: str):
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


send_email_templates = _load(
    "send_email_templates", os.path.join(ROOT, "functions", "send_email", "templates.py")
)
weekly_digest_templates = _load(
    "weekly_digest_templates", os.path.join(ROOT, "functions", "weekly_digest", "templates.py")
)


def test_call_email_flags_urgent_calls_in_subject():
    call = {
        "call_id": "abc123",
        "phone_number": "+15551234567",
        "call_datetime": "2026-07-02T14:30:00+00:00",
        "extracted_name": None,
        "category": "maintenance",
        "urgency_flags": ["maintenance_emergency"],
        "action_items": ["Dispatch plumber"],
        "transcript_s3_key": "transcripts/2026/07/abc123.txt",
        "s3_audio_key": "archive/2026/07/abc123.wav",
    }
    subject, body = send_email_templates.build_call_email(call, "Burst pipe reported.")
    assert "⚠ FLAGGED" in subject
    assert "maintenance_emergency" in body
    assert "Dispatch plumber" in body
    assert "Burst pipe reported." in body


def test_call_email_omits_badge_when_no_flags():
    call = {
        "call_id": "abc123",
        "phone_number": "+15551234567",
        "call_datetime": "2026-07-02T14:30:00+00:00",
        "extracted_name": None,
        "category": "leasing",
        "urgency_flags": [],
        "action_items": [],
        "transcript_s3_key": "transcripts/2026/07/abc123.txt",
        "s3_audio_key": "archive/2026/07/abc123.wav",
    }
    subject, body = send_email_templates.build_call_email(call, "Caller asked about a 2BR unit.")
    assert "FLAGGED" not in subject
    assert "- none" in body


def test_digest_groups_by_category_and_lists_urgent_calls():
    calls = [
        {"phone_number": "+1111", "category": "maintenance", "urgency_flags": ["maintenance_emergency"], "action_items": ["fix it"], "summary_s3_key": "s3://x/1"},
        {"phone_number": "+2222", "category": "leasing", "urgency_flags": [], "action_items": [], "summary_s3_key": "s3://x/2"},
    ]
    subject, body = weekly_digest_templates.build_digest_email(calls, "2026-06-29")
    assert "2026-06-29" in subject
    assert "Total calls processed: 2" in body
    assert "Urgent/High-Risk Calls (1)" in body
    assert "+1111" in body
