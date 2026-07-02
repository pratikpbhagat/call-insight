"""Defensive parsing of incoming recording filenames.

Expected filename convention (document this with whoever configures the
phone system's export/upload job):

    <e164_phone_number>_<YYYYMMDDTHHMMSSZ>_<call_uuid>.<ext>

Example:
    +15551234567_20260702T143000Z_8f14e45f-ceea-467e-b2e8-9a86b6b5c8e5.wav

This is the #1 source of pipeline fragility if the phone system's export
format ever changes, so a filename that doesn't match is NOT a fatal
error: we fall back to S3 object metadata / a generated call_id and flag
the record with `filename_warning` rather than crashing or misrouting.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

FILENAME_RE = re.compile(
    r"^(?P<phone>\+?[0-9]{7,15})_"
    r"(?P<datetime>\d{8}T\d{6}Z)_"
    r"(?P<call_id>[0-9a-fA-F-]{36})"
    r"\.(?P<ext>wav|mp3|mp4|flac|ogg)$"
)


@dataclass
class ParsedFilename:
    phone_number: str
    call_datetime: str  # ISO 8601
    call_id: str
    extension: str


def parse_filename(filename: str) -> Optional[ParsedFilename]:
    match = FILENAME_RE.match(filename)
    if not match:
        return None

    raw_dt = match.group("datetime")
    call_datetime = datetime.strptime(raw_dt, "%Y%m%dT%H%M%SZ").replace(
        tzinfo=timezone.utc
    )

    return ParsedFilename(
        phone_number=match.group("phone"),
        call_datetime=call_datetime.isoformat(),
        call_id=match.group("call_id").lower(),
        extension=match.group("ext"),
    )
