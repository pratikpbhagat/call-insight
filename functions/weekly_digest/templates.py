"""Weekly digest email body, following docs/design.md section 6."""

from collections import Counter

CATEGORY_ORDER = ["maintenance", "rent_payment", "leasing", "complaint", "vendor", "other"]
CATEGORY_LABELS = {
    "maintenance": "Maintenance",
    "rent_payment": "Rent/Payment",
    "leasing": "Leasing",
    "complaint": "Complaint",
    "vendor": "Vendor",
    "other": "Other",
}


def build_digest_email(calls: list, week_of: str) -> tuple:
    """Returns (subject, body_text)."""
    subject = f"Weekly Call Summary — {week_of}"

    category_counts = Counter(c.get("category") or "other" for c in calls)
    urgent_calls = [c for c in calls if c.get("urgency_flags")]
    open_action_calls = [c for c in calls if c.get("action_items")]

    lines = [f"Total calls processed: {len(calls)}", "", "By category:"]
    category_line = "  " + "   ".join(
        f"{CATEGORY_LABELS[cat]}: {category_counts.get(cat, 0)}" for cat in CATEGORY_ORDER
    )
    lines.append(category_line)

    lines += ["", f"⚠ Urgent/High-Risk Calls ({len(urgent_calls)}):"]
    if urgent_calls:
        for call in urgent_calls:
            flags = ", ".join(call.get("urgency_flags", []))
            lines.append(f"  - {call['phone_number']} ({flags}): {call.get('summary_s3_key')}")
    else:
        lines.append("  - none")

    lines += ["", f"Open Action Items ({len(open_action_calls)}):"]
    if open_action_calls:
        for call in open_action_calls:
            first_item = call["action_items"][0]
            lines.append(f"  - {call['phone_number']}: {first_item} ({call.get('summary_s3_key')})")
    else:
        lines.append("  - none")

    return subject, "\n".join(lines)
