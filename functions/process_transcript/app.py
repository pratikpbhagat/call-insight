"""Stage 2 — Process Transcript.

Triggered by an EventBridge rule watching Amazon Transcribe job state
changes. On COMPLETED, pulls the raw Transcribe JSON output, writes a
formatted transcript to /transcripts/{YYYY}/{MM}/, updates the `calls`
record, and hands off to the Summarize stage via SQS (so a transient
Claude API failure can retry/backoff without redoing transcription).
"""

import json
import os

import boto3
from common import db, s3_utils
from common.errors import fail_call
from common.logging_utils import get_logger

logger = get_logger("process_transcript")

_sqs = boto3.client("sqs")
_transcribe = boto3.client("transcribe")

SUMMARIZE_QUEUE_URL = os.environ["SUMMARIZE_QUEUE_URL"]
BUCKET_NAME = os.environ["BUCKET_NAME"]


def handler(event, context):
    detail = event["detail"]
    call_id = detail["TranscriptionJobName"]
    job_status = detail["TranscriptionJobStatus"]

    call = db.get_call(call_id)
    if call is None:
        logger.error(
            "received Transcribe event for unknown call_id",
            extra={"call_id": call_id, "stage": "process_transcript"},
        )
        return

    if call["status"] not in ("transcribing",):
        logger.info(
            "call already past transcript processing, skipping duplicate event",
            extra={"call_id": call_id, "stage": "process_transcript"},
        )
        return

    if job_status == "FAILED":
        failure_reason = detail.get("FailureReason", "Transcribe job failed")
        fail_call(
            call_id,
            "process_transcript",
            RuntimeError(failure_reason),
            bucket=BUCKET_NAME,
            audio_key=call.get("s3_audio_key"),
        )
        return

    if job_status != "COMPLETED":
        return  # IN_PROGRESS / QUEUED — nothing to do yet

    try:
        job = _transcribe.get_transcription_job(TranscriptionJobName=call_id)["TranscriptionJob"]
        raw_key = _output_key_from_job(job)

        raw_transcript = json.loads(s3_utils.get_text(BUCKET_NAME, raw_key))
        transcript_text = raw_transcript["results"]["transcripts"][0]["transcript"]

        call_datetime = call["call_datetime"]
        from datetime import datetime

        when = datetime.fromisoformat(call_datetime)
        prefix = s3_utils.dated_prefix("transcripts", when)

        text_key = f"{prefix}/{call_id}.txt"
        json_key = f"{prefix}/{call_id}.json"
        s3_utils.put_text(BUCKET_NAME, text_key, transcript_text)
        s3_utils.put_text(BUCKET_NAME, json_key, json.dumps(raw_transcript), content_type="application/json")

        db.update_call(
            call_id,
            status="transcribed",
            transcript_s3_key=text_key,
        )

        _sqs.send_message(
            QueueUrl=SUMMARIZE_QUEUE_URL,
            MessageBody=json.dumps({"call_id": call_id}),
        )

        logger.info(
            "transcript processed",
            extra={"call_id": call_id, "stage": "process_transcript", "s3_key": text_key},
        )
    except Exception as exc:  # noqa: BLE001
        fail_call(
            call_id,
            "process_transcript",
            exc,
            bucket=BUCKET_NAME,
            audio_key=call.get("s3_audio_key"),
        )


def _output_key_from_job(job: dict) -> str:
    """We always set OutputBucketName/OutputKey ourselves at job-start
    time (see functions/ingest/app.py), so reconstruct that same key
    rather than parsing the pre-signed TranscriptFileUri."""
    return f"transcripts/raw/{job['TranscriptionJobName']}.json"
