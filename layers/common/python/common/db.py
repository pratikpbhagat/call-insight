"""DynamoDB access for the `calls` table.

Table layout (see docs/design.md section 4):
    call_id (PK)
    gsi1_pk        - constant "CALL", used with call_datetime as the range
                     key on the `gsi_by_date` GSI so the weekly digest can
                     do a single Query instead of a table Scan.
    status         - received/transcribing/transcribed/summarizing/
                     summarized/emailed/failed
    category, urgency_flags, action_items, transcript_s3_key,
    summary_s3_key, error_message, created_at, updated_at
"""

import os
from datetime import datetime, timezone
from typing import Any, Optional

import boto3
from boto3.dynamodb.conditions import Key

_dynamodb = boto3.resource("dynamodb")

GSI1_PK = "CALL"


def _table():
    return _dynamodb.Table(os.environ["CALLS_TABLE_NAME"])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_call(
    call_id: str,
    s3_audio_key: str,
    phone_number: str,
    call_datetime: str,
    extracted_name: Optional[str] = None,
    status: str = "received",
    filename_warning: Optional[str] = None,
) -> dict:
    """Idempotent: if the record already exists, returns it unchanged
    instead of overwriting (guards against duplicate S3 event delivery)."""
    existing = get_call(call_id)
    if existing is not None:
        return existing

    now = _now()
    item = {
        "call_id": call_id,
        "gsi1_pk": GSI1_PK,
        "s3_audio_key": s3_audio_key,
        "phone_number": phone_number,
        "extracted_name": extracted_name,
        "call_datetime": call_datetime,
        "status": status,
        "category": None,
        "urgency_flags": [],
        "transcript_s3_key": None,
        "summary_s3_key": None,
        "action_items": [],
        "error_message": None,
        "created_at": now,
        "updated_at": now,
    }
    if filename_warning:
        item["filename_warning"] = filename_warning

    _table().put_item(Item=item)
    return item


def get_call(call_id: str) -> Optional[dict]:
    response = _table().get_item(Key={"call_id": call_id})
    return response.get("Item")


def update_call(call_id: str, **fields: Any) -> dict:
    fields["updated_at"] = _now()

    update_expr_parts = []
    expr_attr_names = {}
    expr_attr_values = {}
    for i, (key, value) in enumerate(fields.items()):
        name_placeholder = f"#f{i}"
        value_placeholder = f":v{i}"
        update_expr_parts.append(f"{name_placeholder} = {value_placeholder}")
        expr_attr_names[name_placeholder] = key
        expr_attr_values[value_placeholder] = value

    response = _table().update_item(
        Key={"call_id": call_id},
        UpdateExpression="SET " + ", ".join(update_expr_parts),
        ExpressionAttributeNames=expr_attr_names,
        ExpressionAttributeValues=expr_attr_values,
        ReturnValues="ALL_NEW",
    )
    return response["Attributes"]


def mark_failed(call_id: str, stage: str, error_message: str) -> dict:
    return update_call(
        call_id,
        status="failed",
        error_message=f"[{stage}] {error_message}",
    )


def query_calls_since(start_iso: str) -> list:
    response = _table().query(
        IndexName="gsi_by_date",
        KeyConditionExpression=Key("gsi1_pk").eq(GSI1_PK) & Key("call_datetime").gte(start_iso),
    )
    items = response.get("Items", [])
    while "LastEvaluatedKey" in response:
        response = _table().query(
            IndexName="gsi_by_date",
            KeyConditionExpression=Key("gsi1_pk").eq(GSI1_PK) & Key("call_datetime").gte(start_iso),
            ExclusiveStartKey=response["LastEvaluatedKey"],
        )
        items.extend(response.get("Items", []))
    return items
