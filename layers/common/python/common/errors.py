"""Shared failure path: any stage that can't proceed calls `fail_call` so
the file, the DynamoDB record, and an operator alert all end up consistent
— per design doc section 5.6 / 8 (error handling is the top reliability
priority, not an afterthought)."""

import os
from typing import Optional

import boto3

from . import db, s3_utils
from .logging_utils import get_logger

logger = get_logger("errors")

_sns = boto3.client("sns")


def fail_call(
    call_id: str,
    stage: str,
    error: Exception,
    bucket: Optional[str] = None,
    audio_key: Optional[str] = None,
) -> None:
    error_message = str(error)
    logger.error(
        "pipeline stage failed",
        extra={"call_id": call_id, "stage": stage},
        exc_info=error,
    )

    db.mark_failed(call_id, stage, error_message)

    if bucket and audio_key and s3_utils.object_exists(bucket, audio_key):
        filename = audio_key.rsplit("/", 1)[-1]
        failed_key = f"failed/{call_id}/{filename}"
        s3_utils.move_object(bucket, audio_key, failed_key)
        s3_utils.put_text(
            bucket,
            f"failed/{call_id}/error.log",
            f"stage: {stage}\ncall_id: {call_id}\nerror: {error_message}\n",
        )

    topic_arn = os.environ.get("ALERTS_TOPIC_ARN")
    if topic_arn:
        _sns.publish(
            TopicArn=topic_arn,
            Subject=f"CallInsight pipeline failure — {stage}",
            Message=f"call_id: {call_id}\nstage: {stage}\nerror: {error_message}",
        )
