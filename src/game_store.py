"""Semantic search over data/games.json.

The index lives in memory. It is built on the first request after a cold start and
reused until Lambda recycles the environment, so there is no separate ingest step.
"""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import bedrock

GAMES_FILE = Path(__file__).parent / "data" / "games.json"
_index = None


def search(query, top_k):
    global _index
    if _index is None:
        _index = _build_index()
    vector = bedrock.embed(query)
    matches = [
        {"id": game["id"], "title": game["title"], "text": text,
         "score": max(0.0, sum(a * b for a, b in zip(vector, game_vector)))}
        for game, text, game_vector in _index
    ]
    return sorted(matches, key=lambda m: m["score"], reverse=True)[:top_k]


def _build_index():
    games = json.loads(GAMES_FILE.read_text(encoding="utf-8"))
    texts = [to_document(game) for game in games]
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(zip(games, texts, pool.map(bedrock.embed, texts)))


def to_document(game):
    return (
        f"Title: {game['title']}\n"
        f"Description: {game['description']}\n"
        f"Genre: {', '.join(game.get('genre', []))}\n"
        f"Publisher: {game.get('publisher') or 'Unknown'}\n"
        f"Release Date: {game.get('release_date') or 'Unknown'}\n"
        f"Platforms: {', '.join(game.get('platforms', []))}"
    )
