# UdaPlay v2

UdaPlay is an AI research agent that answers questions about video games: titles, release
dates, platforms, genres and publishers. It began as a project for Udacity's *Building Agents*
course. Version 2 runs on Amazon Bedrock and AWS Lambda.

## How it works

```
udaplay.py  ->  API Gateway  ->  Lambda  ->  Bedrock   (Claude, Titan embeddings)
(your computer)  (API key)          |---->  Tavily    (web search, only when needed)
                                    '---->  DynamoDB  (conversation history)
```

Each question goes through four steps, in `src/agent.py`:

1. **Retrieve:** find the closest records in `src/data/games.json` by meaning.
2. **Evaluate:** Claude judges whether those records answer the question.
3. **Web search:** if they don't fully answer it, search the web with Tavily.
4. **Respond:** Claude writes an answer that cites its sources.

## What changed from v1

| | v1 | v2 |
| --- | --- | --- |
| Runs on | Your computer | AWS Lambda |
| Answers | OpenAI `gpt-4.1-mini` | Claude Haiku 5.5 on Bedrock |
| Search index | ChromaDB on disk | In memory, with Titan embeddings |
| Evaluation | Fixed score thresholds | Claude's judgment |
| Web search | Tavily | Tavily |
| History | `logs/sessions/` files | DynamoDB, kept for 30 days |
| Secrets | `.env` file | AWS Systems Manager; no OpenAI key |

`--rebuild`, `--data`, `--persist-path` and `--log-dir` are gone. The index is now built
automatically.

## Set up

You need an AWS account, plus:

- the [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html), signed in
- the [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html)
- Python 3.13
- a [Tavily](https://tavily.com) API key (optional; without one, UdaPlay uses only `games.json`)

Run the commands from this folder, in a macOS, Linux or WSL terminal. They use the
`ca-central-1` Region. To use another, change it here and in `samconfig.toml`.

**1. Check that your account can use both models.** The first Claude call subscribes your
account, which can take up to 15 minutes and needs AWS Marketplace permissions.

```bash
aws bedrock-runtime converse --region ca-central-1 \
  --model-id global.anthropic.claude-haiku-5-5 \
  --messages '[{"role":"user","content":[{"text":"Hello"}]}]'

aws bedrock get-foundation-model --region ca-central-1 \
  --model-identifier amazon.titan-embed-text-v2:0
```

**2. Store your Tavily key** (optional). The key won't show as you paste it.

```bash
read -rs TAVILY_KEY
aws ssm put-parameter --region ca-central-1 --name /udaplay/tavily-api-key \
  --type SecureString --value "$TAVILY_KEY"
unset TAVILY_KEY
```

**3. Deploy.**

```bash
sam build
sam deploy
```

**4. Connect the command-line client,** using `AskUrl` and `ApiKeyId` from the deploy output.

```bash
export UDAPLAY_URL="<AskUrl>"
export UDAPLAY_API_KEY=$(aws apigateway get-api-key --region ca-central-1 \
  --api-key "<ApiKeyId>" --include-value --query value --output text)
```

## Use it

```bash
python3 udaplay.py "Who published Elden Ring and what platforms is it on?"
python3 udaplay.py --session      # ask follow-up questions
```

Or call the API directly:

```bash
curl -X POST "$UDAPLAY_URL" \
  -H "x-api-key: $UDAPLAY_API_KEY" -H "Content-Type: application/json" \
  -d '{"question": "When did Hades release?"}'
```

The response includes a `session_id`. Send it with the next question to continue the
conversation. `top_k` (1 to 10, default 5) sets how many local records to retrieve.

| Status | Meaning |
| --- | --- |
| 400 | The request is not valid |
| 403 | The API key is missing or wrong |
| 429 | Too many requests |
| 502 | A model or AWS call failed; see the logs |
| 504 | It took too long |

## Change it

- **Add games:** edit `src/data/games.json`, then run `sam build && sam deploy`. This suits up
  to a few hundred games. Beyond that, the first request after an idle period gets slow, so
  move to a vector store such as Amazon S3 Vectors.
- **Change the model:** run `sam deploy --parameter-overrides ChatModelId=<id>`. Some models,
  including Claude Sonnet 5.5 and Opus 5.5, reject the default `ModelExtraFields`; change its
  default in `template.yaml` to `'{}'` for those.
- **Keep data in one area:** the `global` setting lets Bedrock process requests in any
  supported Region. Use `--parameter-overrides InferenceScope=ca` (or `us`, `eu` and so on) to
  narrow that. Questions that need a web search still go to Tavily.

## Test

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

The tests use fake AWS services, so they cost nothing and need no account.

## Costs and security

- You pay AWS and Tavily for usage. The API allows 5 requests a second and 500 a day, but AWS
  applies those limits loosely, so set an AWS Budgets alert as well.
- Keep the API key private. Don't put it in a web page or mobile app; add user sign-in first.
- Questions and answers are stored in DynamoDB and deleted after about 30 days. They are not
  written to the logs.

## Logs and removal

```bash
sam logs --stack-name udaplay-v2 --region ca-central-1 --tail

# Remove everything, including conversation history
sam delete --stack-name udaplay-v2 --region ca-central-1
aws ssm delete-parameter --region ca-central-1 --name /udaplay/tavily-api-key
```

## Files

| Path | What it does |
| --- | --- |
| `src/app.py` | Lambda entry point: checks requests, returns errors |
| `src/agent.py` | The four-step workflow and prompts |
| `src/bedrock.py` | Calls to Claude and Titan |
| `src/game_store.py` | Search over the game data |
| `src/web_search.py` | Tavily search |
| `src/sessions.py` | Conversation history |
| `src/data/games.json` | The game data |
| `udaplay.py` | Command-line client |
| `template.yaml` | AWS resources |
| `samconfig.toml` | Stack name and Region |
| `tests/` | Unit tests |
