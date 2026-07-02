"""Prompt construction for the Summarize stage.

Single Claude call per transcript: the model classifies the category
itself and is given per-category formatting guidance inline, so we get
the doc's "different prompt templates per category" nice-to-have
without a second round-trip. The model is instructed to return strict
JSON so downstream email formatting never has to parse free text.
"""

import json

CATEGORIES = ["maintenance", "rent_payment", "leasing", "complaint", "vendor", "other"]

URGENCY_FLAGS = [
    "maintenance_emergency",
    "rent_issue",
    "legal_threat",
    "angry_tenant",
    "habitability_safety",
    "complaint",
    "lease_violation",
]

CATEGORY_FORMAT_HINTS = {
    "maintenance": "Note the reported issue, location in the unit, and whether it sounds urgent/safety-related.",
    "rent_payment": "Note the amount, due date, and whether this is a promise-to-pay, dispute, or a completed payment.",
    "leasing": "Note the unit/property of interest, move-in timeline, and any qualification details mentioned.",
    "complaint": "Note who/what the complaint is about and whether it has happened before.",
    "vendor": "Note the vendor name, service performed or requested, and any scheduling or invoice details.",
    "other": "Summarize the caller's intent plainly; do not force it into another category.",
}

SYSTEM_PROMPT = f"""You are an assistant that reads phone call transcripts for a business
that handles inbound/outbound calls (e.g. property management, support, sales) and produces
a structured record of the call. Always respond with a single JSON object and nothing else —
no prose before or after, no markdown code fences.

Classify the call into exactly one category from: {json.dumps(CATEGORIES)}.

Identify zero or more urgency flags from: {json.dumps(URGENCY_FLAGS)}. Only include a flag if the
transcript clearly supports it — do not guess.

Category-specific guidance for the summary:
{json.dumps(CATEGORY_FORMAT_HINTS, indent=2)}

Return JSON matching exactly this shape:
{{
  "category": "<one of the categories above>",
  "urgency_flags": ["<zero or more flags above>"],
  "summary_text": "<1-3 paragraph plain-language summary of the call>",
  "action_items": ["<short, concrete follow-up action>", "..."]
}}

If there are no action items, return an empty list. Never invent details not present in the
transcript."""


def build_messages(transcript_text: str) -> list:
    return [
        {
            "role": "user",
            "content": f"Transcript:\n\n{transcript_text}",
        }
    ]


def parse_and_validate(raw_text: str) -> dict:
    """Defensively parses Claude's JSON response (stripping accidental
    markdown code fences) and validates category/flags against the
    allowed vocab, so a bad response fails loudly instead of silently
    producing a mis-tagged call."""
    text = raw_text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.split("\n", 1)[1] if "\n" in text else text

    data = json.loads(text)

    if data.get("category") not in CATEGORIES:
        raise ValueError(f"model returned unknown category: {data.get('category')!r}")
    invalid_flags = set(data.get("urgency_flags", [])) - set(URGENCY_FLAGS)
    if invalid_flags:
        raise ValueError(f"model returned unknown urgency_flags: {invalid_flags}")

    return {
        "category": data["category"],
        "urgency_flags": data.get("urgency_flags", []),
        "summary_text": data["summary_text"],
        "action_items": data.get("action_items", []),
    }
