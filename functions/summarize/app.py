"""Stage 3 — Summarize with Claude.

Triggered by SQS (SummarizeQueue). Reads the transcript, asks Claude for
structured JSON (category, urgency flags, summary, action items), writes
the summary to /summaries/, updates the `calls` record, and hands off to
the Send Email stage via SQS.

A malformed/failed response raises, which puts the SQS message back for
retry; after `maxReceiveCount` retries it lands in the DLQ per template.yaml.
"""

import json
import os

import anthropic
import boto3
from common import db, s3_utils
from common.logging_utils import get_logger
from prompts import SYSTEM_PROMPT, build_messages, parse_and_validate

logger = get_logger("summarize")

_secrets = boto3.client("secretsmanager")
_sqs = boto3.client("sqs")

BUCKET_NAME = os.environ["BUCKET_NAME"]
EMAIL_QUEUE_URL = os.environ["EMAIL_QUEUE_URL"]
CLAUDE_API_SECRET_ARN = os.environ["CLAUDE_API_SECRET_ARN"]
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5")

_client = None  # lazily created per warm container, cached across invocations


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        secret = json.loads(_secrets.get_secret_value(SecretId=CLAUDE_API_SECRET_ARN)["SecretString"])
        _client = anthropic.Anthropic(api_key=secret["api_key"])
    return _client


def handler(event, context):
    for record in event["Records"]:
        body = json.loads(record["body"])
        _process_call(body["call_id"])


def _process_call(call_id: str) -> None:
    call = db.get_call(call_id)
    if call is None:
        logger.error("summarize: unknown call_id", extra={"call_id": call_id, "stage": "summarize"})
        return

    if call["status"] not in ("transcribed",):
        logger.info(
            "call already summarized, skipping duplicate message",
            extra={"call_id": call_id, "stage": "summarize"},
        )
        return

    try:
        transcript_text = s3_utils.get_text(BUCKET_NAME, call["transcript_s3_key"])

        response = _get_client().messages.create(
            model=CLAUDE_MODEL,
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            messages=build_messages(transcript_text),
        )
        result = parse_and_validate(response.content[0].text)

        from datetime import datetime

        when = datetime.fromisoformat(call["call_datetime"])
        prefix = s3_utils.dated_prefix("summaries", when)
        json_key = f"{prefix}/{call_id}.json"
        text_key = f"{prefix}/{call_id}.txt"

        s3_utils.put_text(BUCKET_NAME, json_key, json.dumps(result, indent=2), content_type="application/json")
        s3_utils.put_text(BUCKET_NAME, text_key, _format_summary_text(result))

        db.update_call(
            call_id,
            status="summarized",
            category=result["category"],
            urgency_flags=result["urgency_flags"],
            action_items=result["action_items"],
            summary_s3_key=text_key,
        )

        _sqs.send_message(QueueUrl=EMAIL_QUEUE_URL, MessageBody=json.dumps({"call_id": call_id}))

        logger.info(
            "call summarized",
            extra={"call_id": call_id, "stage": "summarize", "s3_key": text_key},
        )
    except Exception:
        # Deliberately don't mark the call failed here — transient errors
        # (Claude rate limits, malformed-but-retriable JSON) should retry
        # via the queue's redrive policy. functions/dlq_handler picks up
        # the call only once it's truly dead-lettered.
        logger.exception(
            "summarize attempt failed, will retry via SQS",
            extra={"call_id": call_id, "stage": "summarize"},
        )
        raise


def _format_summary_text(result: dict) -> str:
    lines = [f"Category: {result['category']}"]
    if result["urgency_flags"]:
        lines.append(f"Urgency flags: {', '.join(result['urgency_flags'])}")
    lines.append("")
    lines.append(result["summary_text"])
    lines.append("")
    lines.append("Action Items:")
    if result["action_items"]:
        lines.extend(f"- {item}" for item in result["action_items"])
    else:
        lines.append("- none")
    return "\n".join(lines)
