"""Stage 4 — Send Per-Call Email.

Triggered by SQS (EmailQueue). Builds the per-call summary email,
attaches the transcript as a TXT file, sends via SES, and marks the call
`emailed`. On success, the original audio is moved from /processing/ to
/archive/ — that's the point the file is considered "done" per the
retention policy in docs/design.md section 7.
"""

import json
import os
from datetime import datetime
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import boto3
from common import db, s3_utils
from common.logging_utils import get_logger
from templates import build_call_email

logger = get_logger("send_email")

_ses = boto3.client("ses")

BUCKET_NAME = os.environ["BUCKET_NAME"]
SUMMARY_FROM_EMAIL = os.environ["SUMMARY_FROM_EMAIL"]
SUMMARY_TO_EMAIL = os.environ["SUMMARY_TO_EMAIL"]


def handler(event, context):
    for record in event["Records"]:
        body = json.loads(record["body"])
        _process_call(body["call_id"])


def _process_call(call_id: str) -> None:
    call = db.get_call(call_id)
    if call is None:
        logger.error("send_email: unknown call_id", extra={"call_id": call_id, "stage": "send_email"})
        return

    if call["status"] == "emailed":
        logger.info(
            "call already emailed, skipping duplicate message",
            extra={"call_id": call_id, "stage": "send_email"},
        )
        return

    try:
        summary_json_key = _summary_json_key(call["summary_s3_key"])
        summary = json.loads(s3_utils.get_text(BUCKET_NAME, summary_json_key))
        transcript_text = s3_utils.get_text(BUCKET_NAME, call["transcript_s3_key"])

        subject, body_text = build_call_email(call, summary["summary_text"])

        message = MIMEMultipart()
        message["Subject"] = subject
        message["From"] = SUMMARY_FROM_EMAIL
        message["To"] = SUMMARY_TO_EMAIL
        message.attach(MIMEText(body_text, "plain"))

        attachment = MIMEApplication(transcript_text.encode("utf-8"))
        attachment.add_header(
            "Content-Disposition", "attachment", filename=f"transcript-{call_id}.txt"
        )
        message.attach(attachment)

        _ses.send_raw_email(
            Source=SUMMARY_FROM_EMAIL,
            Destinations=[SUMMARY_TO_EMAIL],
            RawMessage={"Data": message.as_string()},
        )

        _archive_audio(call)

        db.update_call(call_id, status="emailed")

        logger.info("call emailed", extra={"call_id": call_id, "stage": "send_email"})
    except Exception:
        logger.exception(
            "send_email attempt failed, will retry via SQS",
            extra={"call_id": call_id, "stage": "send_email"},
        )
        raise


def _summary_json_key(summary_text_key: str) -> str:
    return summary_text_key.rsplit(".", 1)[0] + ".json"


def _archive_audio(call: dict) -> None:
    audio_key = call.get("s3_audio_key")
    if not audio_key or not s3_utils.object_exists(BUCKET_NAME, audio_key):
        return
    filename = audio_key.rsplit("/", 1)[-1]
    when = datetime.fromisoformat(call["call_datetime"])
    archive_key = f"{s3_utils.dated_prefix('archive', when)}/{filename}"
    s3_utils.move_object(BUCKET_NAME, audio_key, archive_key)
    db.update_call(call["call_id"], s3_audio_key=archive_key)
