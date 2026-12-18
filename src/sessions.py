"""Conversation history in DynamoDB: one item per question and answer."""
import os
import time
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

KEEP_DAYS = 30
table = boto3.resource("dynamodb").Table(os.environ["SESSIONS_TABLE"])


def load(session_id, max_turns=6):
    """Return the latest turns, oldest first."""
    items = table.query(
        KeyConditionExpression=Key("session_id").eq(session_id),
        ScanIndexForward=False,
        Limit=max_turns,
    )["Items"]
    return [{"question": i["question"], "answer": i["answer"]} for i in reversed(items)]


def save(session_id, result):
    table.put_item(Item={
        "session_id": session_id,
        "asked_at": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        "question": result["question"],
        "answer": result["answer"],
        "confidence": Decimal(str(result["confidence"])),
        "used_web_fallback": result["used_web_fallback"],
        "citations": result["citations"],
        "expires_at": int(time.time()) + KEEP_DAYS * 86400,
    })
