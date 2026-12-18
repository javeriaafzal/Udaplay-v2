"""Calls to Amazon Bedrock: one for text, one for embeddings."""
import json
import os

import boto3
from botocore.config import Config

CHAT_MODEL_ID = os.environ["CHAT_MODEL_ID"]
EMBED_MODEL_ID = os.environ["EMBED_MODEL_ID"]
# Model-specific request fields, as JSON (for example to turn thinking off).
EXTRA_FIELDS = json.loads(os.environ.get("MODEL_EXTRA_FIELDS", "{}"))

# API Gateway gives up after 29 seconds, so don't spend that time on retries.
client = boto3.client(
    "bedrock-runtime",
    config=Config(connect_timeout=2, read_timeout=15, retries={"total_max_attempts": 1}),
)


def generate(system, prompt, max_tokens=1024):
    """Return (text, truncated)."""
    request = {
        "modelId": CHAT_MODEL_ID,
        "system": [{"text": system}],
        "messages": [{"role": "user", "content": [{"text": prompt}]}],
        "inferenceConfig": {"maxTokens": max_tokens},
    }
    if EXTRA_FIELDS:
        request["additionalModelRequestFields"] = EXTRA_FIELDS
    result = client.converse(**request)
    # Responses can also hold reasoning blocks; keep only the text.
    blocks = result["output"]["message"]["content"]
    text = "".join(b["text"] for b in blocks if "text" in b)
    return text, result["stopReason"] == "max_tokens"


def embed(text):
    """Return a unit-length vector, so a dot product is the cosine similarity."""
    response = client.invoke_model(
        modelId=EMBED_MODEL_ID,
        body=json.dumps({"inputText": text, "dimensions": 512, "normalize": True}),
    )
    return json.loads(response["body"].read())["embedding"]
