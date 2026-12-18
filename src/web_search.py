"""Tavily web search. Optional: without an API key, UdaPlay uses local data only."""
import json
import logging
import os
import urllib.request

import boto3
from botocore.config import Config

logger = logging.getLogger()
ssm = boto3.client("ssm", config=Config(connect_timeout=2, read_timeout=3))
_api_key = None


def search(query, max_results=5):
    """Return (results, note). The note explains an empty result."""
    api_key = _get_api_key()
    if not api_key:
        return [], "Web search skipped: no Tavily API key is set."

    request = urllib.request.Request(
        "https://api.tavily.com/search",
        data=json.dumps({
            "query": query, "search_depth": "advanced", "max_results": max_results,
        }).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            rows = json.load(response).get("results", [])
    except (OSError, ValueError) as err:  # HTTP errors, timeouts, bad JSON
        logger.warning("Tavily search failed: %s", err)
        return [], "Web search failed."
    results = [
        {"title": r.get("title") or "Untitled", "url": r["url"], "text": r.get("content") or ""}
        for r in rows if r.get("url")
    ]
    return results, f"Web search returned {len(results)} results."


def _get_api_key():
    global _api_key
    if _api_key is None:
        try:
            _api_key = ssm.get_parameter(
                Name=os.environ["TAVILY_PARAMETER"], WithDecryption=True
            )["Parameter"]["Value"]
        except ssm.exceptions.ParameterNotFound:
            return None
    return _api_key
