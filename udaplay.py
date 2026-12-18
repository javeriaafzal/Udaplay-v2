#!/usr/bin/env python3
"""Command-line client for UdaPlay v2. Needs only the Python standard library."""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request


def ask(question, session_id=None, top_k=5):
    body = {"question": question, "top_k": top_k}
    if session_id:
        body["session_id"] = session_id
    request = urllib.request.Request(
        os.environ["UDAPLAY_URL"],
        data=json.dumps(body).encode(),
        headers={"x-api-key": os.environ["UDAPLAY_API_KEY"], "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=35) as response:
            return json.load(response)
    except urllib.error.HTTPError as err:
        detail = err.read().decode(errors="replace")
        try:
            data = json.loads(detail)
            detail = data.get("error") or data.get("message") or detail
        except ValueError:
            pass
        raise RuntimeError(f"HTTP {err.code}: {detail}") from None
    except OSError as err:
        raise RuntimeError(f"Could not reach UdaPlay: {err}") from None


def to_markdown(r):
    def bullets(lines):
        return "\n".join(f"- {line}" for line in lines) or "- None"

    evaluation = r["retrieval_evaluation"]
    cut = "\n\n(The answer was cut off at the length limit.)" if r["truncated"] else ""
    return (
        f"## UdaPlay Response\n\n"
        f"**Question:** {r['question']}\n\n"
        f"**Confidence:** {r['confidence']:.2f}\n"
        f"**Retrieval Sufficiency:** {evaluation['sufficiency']}\n"
        f"**Evaluation Rationale:** {evaluation['rationale']}\n"
        f"**Used Web Fallback:** {'Yes' if r['used_web_fallback'] else 'No'}\n\n"
        f"### Execution Trace\n{bullets(r['execution_trace'])}\n\n"
        f"### Tool Usage\n{bullets(r['tool_usage'])}\n\n"
        f"### Answer\n{r['answer']}{cut}\n\n"
        f"### Sources\n{bullets('[{number}] {source}'.format(**c) for c in r['citations'])}\n"
    )


def main():
    parser = argparse.ArgumentParser(description="Ask UdaPlay about video games")
    parser.add_argument("question", nargs="?")
    parser.add_argument("--session", action="store_true", help="ask follow-up questions")
    parser.add_argument("--top-k", type=int, default=5, help="local records to retrieve (1-10)")
    args = parser.parse_args()
    if not args.session and not args.question:
        parser.error("give a question, or use --session")
    for name in ("UDAPLAY_URL", "UDAPLAY_API_KEY"):
        if not os.environ.get(name):
            parser.error(f"set the {name} environment variable (see README.md)")

    if not args.session:
        try:
            print(to_markdown(ask(args.question, top_k=args.top_k)))
        except RuntimeError as err:
            sys.exit(str(err))
        return

    print("UdaPlay session started. Type 'exit' to end.")
    session_id, question = None, args.question
    while True:
        try:
            question = question or input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if question.lower() in ("exit", "quit"):
            break
        if question:
            try:
                result = ask(question, session_id, args.top_k)
                session_id = result["session_id"]
                print(to_markdown(result))
            except RuntimeError as err:
                print(err)
        question = None
    if session_id:
        print(f"\nSession ID: {session_id}")


if __name__ == "__main__":
    main()
