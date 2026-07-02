"""Stage 1 — Ingest & Trigger Transcribe.

Triggered by S3 ObjectCreated on /incoming/. Validates the filename,
writes the initial `calls` record, kicks off an async Transcribe job,
and moves the file to /processing/ so a re-delivered S3 event doesn't
reprocess it.
"""

import os
import urllib.parse
import uuid
from datetime import datetime, timezone

import boto3
from common import db, s3_utils
from common.errors import fail_call
from common.filename_parser import parse_filename
from common.logging_utils import get_logger

logger = get_logger("ingest")

_transcribe = boto3.client("transcribe")

TRANSCRIBE_OUTPUT_PREFIX = os.environ.get("TRANSCRIBE_OUTPUT_PREFIX", "transcripts/raw")


def handler(event, context):
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
        _process_record(bucket, key)


def _process_record(bucket: str, key: str) -> None:
    filename = key.rsplit("/", 1)[-1]
    parsed = parse_filename(filename)

    filename_warning = None
    if parsed:
        call_id = parsed.call_id
        phone_number = parsed.phone_number
        call_datetime = parsed.call_datetime
    else:
        filename_warning = (
            f"filename '{filename}' did not match the expected "
            "<phone>_<YYYYMMDDTHHMMSSZ>_<uuid>.<ext> pattern; "
            "falling back to generated call_id and S3 metadata"
        )
        logger.warning(filename_warning, extra={"s3_bucket": bucket, "s3_key": key})
        call_id = str(uuid.uuid4())
        head = boto3.client("s3").head_object(Bucket=bucket, Key=key)
        metadata = head.get("Metadata", {})
        phone_number = metadata.get("phone-number", "UNKNOWN")
        call_datetime = head["LastModified"].astimezone(timezone.utc).isoformat()

    log = get_logger("ingest")
    try:
        existing = db.get_call(call_id)
        if existing and existing["status"] != "received":
            log.info(
                "call already past ingest, skipping duplicate event",
                extra={"call_id": call_id, "stage": "ingest"},
            )
            return

        db.create_call(
            call_id=call_id,
            s3_audio_key=key,
            phone_number=phone_number,
            call_datetime=call_datetime,
            filename_warning=filename_warning,
        )

        media_uri = f"s3://{bucket}/{key}"
        output_key = f"{TRANSCRIBE_OUTPUT_PREFIX}/{call_id}.json"
        _transcribe.start_transcription_job(
            TranscriptionJobName=call_id,
            Media={"MediaFileUri": media_uri},
            MediaFormat=(parsed.extension if parsed else filename.rsplit(".", 1)[-1]),
            LanguageCode="en-US",
            OutputBucketName=bucket,
            OutputKey=output_key,
        )

        processing_key = f"processing/{filename}"
        s3_utils.move_object(bucket, key, processing_key)

        db.update_call(call_id, status="transcribing", s3_audio_key=processing_key)

        log.info(
            "started transcription job",
            extra={"call_id": call_id, "stage": "ingest", "s3_bucket": bucket, "s3_key": processing_key},
        )
    except Exception as exc:  # noqa: BLE001 - any failure here routes to /failed/
        fail_call(call_id, "ingest", exc, bucket=bucket, audio_key=key)
