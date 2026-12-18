"""Lambda entry point for POST /ask."""
import json
import logging
import re
from uuid import uuid4

from botocore.exceptions import ClientError, ConnectTimeoutError, ReadTimeoutError

import agent
import sessions

logger = logging.getLogger()
logger.setLevel(logging.INFO)

MAX_QUESTION_CHARS = 2000
DEFAULT_TOP_K = 5
MAX_TOP_K = 10
SESSION_ID = re.compile(r"[0-9a-f]{32}")


class BadRequest(Exception):
    """The caller sent something we can't use. The message is safe to return."""


def handler(event, context):
    try:
        question, session_id, top_k = parse_request(event)
        history = sessions.load(session_id) if session_id else []
        session_id = session_id or uuid4().hex
        result = agent.answer(question, history, top_k)
        try:
            sessions.save(session_id, result)
        except ClientError:
            # The answer is still good; only follow-up questions lose context.
            logger.exception("Could not save the session")
        return respond(200, {"session_id": session_id, **result})
    except BadRequest as err:
        return respond(400, {"error": str(err)})
    except (ReadTimeoutError, ConnectTimeoutError):
        logger.warning("An AWS call timed out")
        return respond(504, {"error": "That took too long. Please try again."})
    except ClientError as err:
        code = err.response["Error"]["Code"]
        logger.error("%s failed with %s: %s", err.operation_name, code,
                     err.response["Error"].get("Message"))
        if code in ("ThrottlingException", "ServiceQuotaExceededException"):
            return respond(429, {"error": "Too many requests. Try again shortly."})
        return respond(502, {"error": "UdaPlay could not answer right now."})


def parse_request(event):
    try:
        body = json.loads(event.get("body") or "")
    except ValueError:
        raise BadRequest("Body must be valid JSON.") from None
    if not isinstance(body, dict):
        raise BadRequest("Body must be a JSON object.")

    question = body.get("question")
    if not isinstance(question, str) or not question.strip():
        raise BadRequest("'question' is required and must be a non-empty string.")
    if len(question) > MAX_QUESTION_CHARS:
        raise BadRequest(f"'question' is over the {MAX_QUESTION_CHARS}-character limit.")

    session_id = body.get("session_id")
    if session_id is not None and not (
        isinstance(session_id, str) and SESSION_ID.fullmatch(session_id)
    ):
        raise BadRequest("'session_id' must be one returned by an earlier answer.")

    top_k = body.get("top_k", DEFAULT_TOP_K)
    if type(top_k) is not int or not 1 <= top_k <= MAX_TOP_K:
        raise BadRequest(f"'top_k' must be a whole number from 1 to {MAX_TOP_K}.")
    return question.strip(), session_id, top_k


def respond(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, ensure_ascii=False),
    }
