"""Per-call email body, following docs/design.md section 6."""

from datetime import datetime


def build_call_email(call: dict, summary_text: str) -> tuple:
    """Returns (subject, body_text). `summary_text` is the AI-generated
    paragraph summary, read from S3 by the caller (not stored on the
    DynamoDB item — only the S3 key is)."""
    when = datetime.fromisoformat(call["call_datetime"])
    call_date = when.strftime("%Y-%m-%d %H:%M UTC")

    urgency_flags = call.get("urgency_flags") or []
    badge = " ⚠ FLAGGED" if urgency_flags else ""
    subject = f"Call Summary — {call['phone_number']} — {call_date}{badge}"

    caller_line = call["phone_number"]
    if call.get("extracted_name"):
        caller_line += f" ({call['extracted_name']})"

    lines = [
        f"Call Date/Time: {call_date}",
        f"Caller: {caller_line}",
        f"Category: {call.get('category', 'uncategorized')}",
    ]
    if urgency_flags:
        lines.append(f"⚠ FLAGGED: {', '.join(urgency_flags)}")

    lines += ["", "Summary:", summary_text or "(summary unavailable)"]

    lines += ["", "Action Items:"]
    action_items = call.get("action_items") or []
    if action_items:
        lines += [f"- {item}" for item in action_items]
    else:
        lines.append("- none")

    lines += [
        "",
        "Full transcript: attached (TXT)",
        f"Transcript S3 key: {call.get('transcript_s3_key')}",
        f"Audio recording S3 key: {call.get('s3_audio_key')}",
    ]

    return subject, "\n".join(lines)
