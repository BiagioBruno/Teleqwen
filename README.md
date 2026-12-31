# Teleqwen

A small personal Telegram bot powered by Qwen through Ollama. The model runs on your
computer, and the bot talks to one private chat only. It remembers your recent
conversation after a restart, and it can tell the current date and time, keep notes
for you, and search the web.

## Requirements

- Python 3.12 or later and `uv`.
- [Ollama](https://ollama.com/download). You don't need to open it: the bot starts it.
- A Telegram bot token created through `@BotFather`.
- Docker Desktop, only if you want to use the Docker mode.

## Start the bot

From the project folder, run:

```bash
bash start.sh
```

Enter your bot token when prompted; the input is hidden. The bot starts Ollama if it
isn't already running, loads Qwen, and connects to Telegram. The first time it also
downloads what is missing, including the model (about 3 GB), so it can take a while.
Keep the terminal open while using it.

When you see `Application started`, send `/start` to your bot on Telegram, then send a
message. The first private chat that contacts it becomes the connected chat; other
chats are rejected. If you prefer to choose the owner yourself, set
`TELEQWEN_ALLOWED_CHAT_ID`.

Press **Ctrl+C** in the terminal to stop the bot. If the bot started Ollama, it stops
it too; if Ollama was already running, it stays on.

## Start the bot with Docker

Open Docker Desktop, then run:

```bash
bash start.sh --docker
```

The bot and the web search run in two small containers, while Ollama runs directly on
your computer. You don't need to start it yourself: the script does it for you, and stops
it when you press **Ctrl+C**. Ollama stays outside because on a Mac containers can't use
the GPU, so Qwen would be much slower inside Docker. This means that `uv` and Ollama must
be installed on your computer in this mode too.

Everything else works the same way, and conversations and notes are still saved in
`data/`. Don't run both modes at the same time, because they share those files. This
mode has been tested only on macOS.

If your computer has enough memory for Docker, you can also try running Ollama in a
container:

```bash
mkdir -p data
TELEQWEN_TOKEN=your-token docker compose -f compose.yaml -f compose.ollama.yaml up --build
```

On Linux, `data/` must be writable by the user with ID 1000.

## Commands and conversation history

- `/start`: show usage instructions.
- `/clear`: erase the saved conversation while keeping the same connected chat and notes.

History is stored in `data/history.json` by default. When it gets too long, the bot
forgets the older part and keeps the most recent messages. The system prompt is defined
in `src/teleqwen/agent/prompt.py`. Restart the bot after changing the prompt; use
`/clear` if you also want to start a fresh conversation.

## Persistent notes

Ask the bot to remember information, find a saved note, or delete it:

- "Remember that the boiler filter was replaced on November 15."
- "When was the boiler filter replaced?"
- "Show all my notes."
- "Delete the note about the boiler filter."

Notes are stored locally in `data/notes.json`, separately from conversation
history. They survive restarts and `/clear`, and remain available after older
messages leave the context. Saving the same text again returns the existing
note. When a note is deleted, the bot always shows its text, so you can check that it
was the right one. Search matches keywords without case sensitivity; it is not semantic search.

## Web search

Ask the bot to look something up, or give it a page to read:

- "Search the web for tomorrow's weather in Rome."
- "Open https://example.com and tell me what it is about."

The search uses [duckduckgo-mcp-server](https://github.com/nickclyde/duckduckgo-mcp-server),
an open source MCP server that needs no account or key. It runs as a separate process,
which the bot downloads, starts, and stops by itself. If it isn't available, the bot
keeps working without web search and tries again later.

Qwen still runs on your computer, but the text it searches for and the addresses of the
pages it opens are sent to the internet. It is also a small model and can make mistakes,
so check anything important. When a tool is used, the terminal shows a line such as
`Executing tool: web_search`.

A web page could contain text written to trick the model. For this reason, after reading
the web the bot can't use your notes until your next message, and it opens only addresses
that you wrote or that appear in the conversation or in the results. This lowers the
risk, but doesn't remove it completely.

## Add more tools

To add tools from another MCP server, edit `mcp.json`, or `docker/mcp.json` for the
Docker mode. Use `command` and `args` for a server that runs on your computer, or `url`
for one that is already running. Under `tools`, list the ones the model can use: the
others stay hidden. It's better to keep the list short, because a small model gets
confused by too many choices.

An MCP server on your computer is a program with your same permissions, so add only
servers you trust and choose a fixed version.

To write your own tool, create a Python function with type hints and a docstring, then
add it to the `ToolRegistry` in `src/teleqwen/main.py`.

## Configuration

Set environment variables before starting the bot:

| Variable | Default | Purpose |
| --- | --- | --- |
| `TELEQWEN_TOKEN_FILE` | – | File containing the bot token, readable only by you (`chmod 600`). |
| `TELEQWEN_TOKEN` | – | Bot token, used if there is no token file. Without either, the bot asks for it. |
| `TELEQWEN_ALLOWED_CHAT_ID` | – | The only chat that can use the bot. Rejected chats are told their ID. |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama server URL; an `/api/chat` suffix is also accepted. |
| `OLLAMA_MODEL` | `qwen3.5:2b` | Model to use. |
| `OLLAMA_NUM_CTX` | the model's maximum | Context window in tokens (262,144 for Qwen 3.5). |
| `OLLAMA_NUM_PREDICT` | `1024` | Maximum length of a reply, in tokens. |
| `TELEQWEN_HISTORY_TOKENS` | `16000` | Saved conversation sent with each message, in estimated tokens. |
| `TELEQWEN_REQUEST_TIMEOUT` | `180` | Maximum seconds for a reply. |
| `TELEQWEN_HISTORY` | `data/history.json` | History file path, relative to the project folder when using `start.sh`. |
| `TELEQWEN_NOTES` | `data/notes.json` | Notes file path, relative to the project folder when using `start.sh`. |
| `TELEQWEN_MCP_CONFIG` | `mcp.json` | File that lists the MCP servers. |

For example, to use a remote Ollama server:

```bash
OLLAMA_URL=http://your-server:11434 bash start.sh
```

A remote server must already be running, with the model downloaded. In Docker mode the
paths of the history, notes, and MCP files can't be changed.

By default Qwen is loaded with the largest context it supports. If it doesn't fit in
memory, the bot tries a smaller one. The conversation it receives is kept much shorter,
because reading a long text takes time: about 45 seconds for 15,000 tokens on an M1 with
8 GB. You can change this with `TELEQWEN_HISTORY_TOKENS`; if you raise it, raise the
timeout too.

## Run as a macOS service

You can also have the bot start by itself when you log in. First move the project out of
Desktop, Documents, or Downloads, because macOS can block background services from
reading those folders.

Save your token in a private file. Run this, paste the token, then press Enter and
**Ctrl+D**:

```bash
mkdir -p ~/.config/teleqwen
(umask 077 && cat > ~/.config/teleqwen/token)
```

Copy `deploy/com.teleqwen.bot.plist` to `~/Library/LaunchAgents/`, replace every
`/Users/YOU` path in the copy, and start the service:

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.teleqwen.bot.plist
```

To stop it, run `launchctl bootout gui/$(id -u)/com.teleqwen.bot`. The log is in
`~/Library/Logs/teleqwen.log`.

## Run the tests

The quick tests need neither a token nor Ollama:

```bash
uv run --locked python -m unittest discover -s tests
uv run --locked ruff check .
uv run --locked mypy
```

### End-to-end tests

These tests use the bot as a real user would, with
[Robot Framework](https://robotframework.org). Robot runs in its own container and
controls the real bot in another one, while Telegram is always simulated, so you don't
need a token. With Docker open, run:

```bash
docker compose -f compose.e2e.yaml up --build --abort-on-container-exit --exit-code-from robot
```

Here the answers of Qwen are written in the tests, so that every feature can be checked
both when it works and when something goes wrong. It takes about three minutes and needs
the internet for the web search. The report is in `e2e/results/report.html`.

To try the main features with the real Qwen, start Ollama and add `E2E=qwen` before the
same command. A small model doesn't always answer the same way, so one of these tests can
fail now and then.

To run only a part of the tests, use Robot's options, for example
`ROBOT_OPTIONS="--suite 08_web"` or `ROBOT_OPTIONS="--include negative"`. When you have
finished, remove the containers with `docker compose -f compose.e2e.yaml down`.

## Troubleshooting

- If Ollama is not found, install it and start the bot again.
- If Ollama fails to start, check the log file shown in the error message.
- If the model doesn't fit in memory, set a smaller `OLLAMA_NUM_CTX`, such as `32768`.
- If Docker is not running, open Docker Desktop and wait until it is ready.
- If Telegram rejects the token, copy it again from `@BotFather`.
- If the token prompt fails, run the script in an interactive terminal or use
  `TELEQWEN_TOKEN_FILE`.
