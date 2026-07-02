"""Stage 5.6 — Error Handler for dead-lettered messages.

Subscribed to both SummarizeDLQ and EmailDLQ. A message only reaches a
DLQ after `maxReceiveCount` failed attempts (see template.yaml), so by
the time this runs the failure is no longer transient — this is what
finally marks the call `failed`, moves the audio to /failed/, and
raises an operator alert (SNS), per docs/design.md section 5.6.
"""

import json
import os

from common import db
from common.errors import fail_call
from common.logging_utils import get_logger

logger = get_logger("dlq_handler")

BUCKET_NAME = os.environ["BUCKET_NAME"]

# ARN suffix identifies which stage's DLQ this message came from.
_STAGE_BY_QUEUE_NAME_FRAGMENT = {
    "summarize-dlq": "summarize",
    "email-dlq": "send_email",
}


def handler(event, context):
    for record in event["Records"]:
        stage = _stage_for(record["eventSourceARN"])
        body = json.loads(record["body"])
        call_id = body["call_id"]

        call = db.get_call(call_id) or {}
        fail_call(
            call_id,
            stage,
            RuntimeError(f"message dead-lettered after repeated {stage} failures"),
            bucket=BUCKET_NAME,
            audio_key=call.get("s3_audio_key"),
        )
        logger.info(
            "dead-lettered call marked failed",
            extra={"call_id": call_id, "stage": stage},
        )


def _stage_for(event_source_arn: str) -> str:
    for fragment, stage in _STAGE_BY_QUEUE_NAME_FRAGMENT.items():
        if fragment in event_source_arn:
            return stage
    return "unknown"
