"""Stage 5 — Weekly Digest.

Triggered by an EventBridge scheduled rule (Monday 8am UTC). Queries the
`calls` table for the past 7 days via the gsi_by_date GSI, groups by
category, and emails a digest to the "bosses" address.
"""

import os
from datetime import datetime, timedelta, timezone

import boto3
from common import db
from common.logging_utils import get_logger
from templates import build_digest_email

logger = get_logger("weekly_digest")

_ses = boto3.client("ses")

SUMMARY_FROM_EMAIL = os.environ["SUMMARY_FROM_EMAIL"]
DIGEST_TO_EMAIL = os.environ["DIGEST_TO_EMAIL"]


def handler(event, context):
    now = datetime.now(timezone.utc)
    week_start = now - timedelta(days=7)

    calls = db.query_calls_since(week_start.isoformat())
    week_of = week_start.strftime("%Y-%m-%d")

    subject, body_text = build_digest_email(calls, week_of)

    _ses.send_email(
        Source=SUMMARY_FROM_EMAIL,
        Destination={"ToAddresses": [DIGEST_TO_EMAIL]},
        Message={
            "Subject": {"Data": subject},
            "Body": {"Text": {"Data": body_text}},
        },
    )

    logger.info(
        "weekly digest sent",
        extra={"stage": "weekly_digest"},
    )
