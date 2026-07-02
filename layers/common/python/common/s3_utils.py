"""Small S3 helpers shared across pipeline stages."""

from datetime import datetime

import boto3

_s3 = boto3.client("s3")


def dated_prefix(prefix: str, when: datetime) -> str:
    """e.g. dated_prefix('transcripts', dt) -> 'transcripts/2026/07'"""
    return f"{prefix}/{when.year:04d}/{when.month:02d}"


def move_object(bucket: str, src_key: str, dest_key: str) -> None:
    """Copy then delete — S3 has no atomic rename."""
    _s3.copy_object(
        Bucket=bucket,
        CopySource={"Bucket": bucket, "Key": src_key},
        Key=dest_key,
    )
    _s3.delete_object(Bucket=bucket, Key=src_key)


def put_text(bucket: str, key: str, content: str, content_type: str = "text/plain") -> None:
    _s3.put_object(Bucket=bucket, Key=key, Body=content.encode("utf-8"), ContentType=content_type)


def get_text(bucket: str, key: str) -> str:
    response = _s3.get_object(Bucket=bucket, Key=key)
    return response["Body"].read().decode("utf-8")


def get_bytes(bucket: str, key: str) -> bytes:
    response = _s3.get_object(Bucket=bucket, Key=key)
    return response["Body"].read()


def object_exists(bucket: str, key: str) -> bool:
    try:
        _s3.head_object(Bucket=bucket, Key=key)
        return True
    except _s3.exceptions.ClientError:
        return False


def console_uri(bucket: str, key: str) -> str:
    return f"https://s3.console.aws.amazon.com/s3/object/{bucket}?prefix={key}"
