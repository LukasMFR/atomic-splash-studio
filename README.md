# Atomic Splash Studio

A single-user, local web workspace for chatting with models served by Atomic Chat, Splash or a compatible Chat Completions server. Follow streamed answers, inspect model-reported reasoning and timings, compare sampling profiles and keep conversations on your machine.

The interface is in French. See the [French quick start](LISEZ_MOI.md) and [web, files and tools guide](docs/WEB_FILES_TOOLS.md).

## What you can do

- Search chat titles, messages and reasoning. Pin, rename, archive or export a thread.
- Stop a generation and keep the partial response. Inspect time to first token, output speed, token counts, finish reason and tool events.
- Save profiles for sampling, penalties, reasoning effort and token budgets.
- Read sanitized Markdown, tables, highlighted code and equations. Prism and MathJax ship with the application.
- Attach documents, send images to a vision-capable model and optionally retrieve web sources with visible tool traces.
- Switch between light, dark and system themes. Use the same workspace on narrow screens with keyboard-accessible drawers.

## Requirements

- Python 3.10 or later with `venv` and `pip`, plus a modern browser.
- A running **local** model server that exposes `GET /v1/models` and `POST /v1/chat/completions`. Studio does not install a model, download weights or start the inference engine.
- An API key if required by that server. Internet access is needed for dependency installation and optional web retrieval.

## Quick start

Start your inference server and load a model. Then run the following in a terminal.

```sh
git clone https://github.com/LukasMFR/atomic-splash-studio.git
cd atomic-splash-studio
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python launch.py
```

On macOS, `./lancer.command` creates the virtual environment if needed, checks imports, installs missing dependencies and launches Studio. After a dependency change, rerun the explicit installation command above.

On Windows PowerShell, after cloning and entering the repository, use the following commands.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe launch.py
```

Open [the workspace](http://127.0.0.1:8765/) if your browser does not open automatically. Use Ctrl+C in the terminal to stop Studio. For a different port or a manually opened browser, run `.venv/bin/python launch.py --port 8766 --no-browser`.

## Connect and send a message

1. Open **Inspecteur → Système**. The default model API is `http://127.0.0.1:1337/v1`. Change it to your engine's actual HTTP loopback address and port if needed.
2. Enter a key if required and click **Enregistrer la connexion**. A blank field leaves an existing key unchanged. Use **Vérifier l'API et les modèles** to refresh the list.
3. Pick a model in the top bar. Type a prompt and press Enter to send, or Shift+Enter to insert a line break. A new conversation is created automatically if needed.
4. Use **Réglages** to tune the next request, **Exécution** for measurements and **Outils** for sources and tool results. Click **Arrêter** to request cancellation.

Use Cmd/Ctrl+K to search, Escape to close a drawer and the arrow keys to navigate inspector tabs. Unsent text stays in memory per conversation until the page reloads. Uploaded files already live on disk and reappear when you reopen their conversation.

### Optional capabilities

| Control | Initial state | Behavior |
| --- | --- | --- |
| Web | Off | Retrieves a supplied HTTPS URL or sends a search query through DDGS before inference. Public GitHub repository links use the GitHub API. |
| Outils | On | Offers arithmetic, date/time and access to sent attachments. With Web enabled, the model can also request searches and page reads. |
| Vision | Off | Includes current image attachments as base64 data URLs for a multimodal model. With Vision off, the model receives a text notice. |

These choices persist in browser storage. **Web can operate even when Outils is off.** Queries may include prompt text, follow-up links or model-generated terms derived from chat context. Keep Web disabled for sensitive work. Treat retrieved text and tool output as untrusted. Check cited sources before relying on them.

### Configuration

Set environment variables before starting the process. Restart after changing them.

| Variable | Purpose |
| --- | --- |
| `ATOMIC_CHAT_API_KEY` | Highest-priority credential for the local inference API. |
| `SPLASH_API_KEY` | Fallback environment credential. |
| `SPLASH_STUDIO_DATA` | Storage directory. Defaults to `data/` in this checkout. Choose a dedicated private directory because Studio sets restrictive permissions where supported. |
| `SPLASH_STUDIO_ALLOWED_ORIGINS` | Additional comma-separated origins accepted by the write-origin check. Leave unset for normal use. This does not enable CORS or change the loopback binding. |

Without an environment override, Studio uses the key entered for this process or retrieves one from the system keyring. It attempts to persist a newly entered key through Python `keyring`. If persistence fails, the key remains available for the session. Check **Système** for the effective source. Avoid putting credentials in prompts, screenshots, tracked files or command history.

## Architecture

```text
Browser  •  web/index.html, app.css, app.js
    │  HTTP, multipart uploads, streamed NDJSON
    ▼
Uvicorn on 127.0.0.1  •  launch.py
    └── FastAPI  •  app/main.py
          ├── SQLite (WAL), config.json, attachments/
          ├── HTTPX → local model API → SSE or NDJSON
          └── app/extensions.py
                ├── document extraction and local tools
                └── optional DDGS, HTTPS and GitHub retrieval
```

The browser uses native JavaScript modules with no frontend build step. The server validates settings, assembles history and file context, proxies model output, runs allowed tools and periodically saves partial replies. Startup marks unfinished streams as interrupted. Markdown passes through Mistune and a Bleach allowlist. Code blocks are displayed as text.

| Local API | Purpose |
| --- | --- |
| `GET /api/health`, `GET /api/capabilities` | Service status, supported extensions, upload limits and optional features |
| `GET /api/models`, `GET/PUT /api/settings` | Model discovery and local configuration |
| `GET/POST /api/chats`, `GET/PATCH/DELETE /api/chats/{id}` | Conversation list, search, paginated history and management |
| `POST /api/chats/{id}/attachments` | Upload one multipart field named `file` |
| `POST /api/chats/{id}/generate`, `POST /api/chats/{id}/stop` | Stream a turn or request cancellation |
| `GET /api/chats/{id}/export?format=json` | Export a thread as JSON, or use `format=md` for Markdown |
| `GET /api/backup-full`, `GET /api/backup` | ZIP snapshot or database only |

A generation request needs `content` and a model selected on the request, chat or server. Optional fields include `params`, `attachment_ids`, `web_enabled`, `tools_enabled` and `send_images`. Read newline-delimited JSON events with `type` and `data` fields. Handle `start`, `delta`, `tool_start`, `tool_result`, `error` and `done`. Check the final status even for HTTP 200.

## Data and backups

- `studio.sqlite3` stores chats, messages, reasoning, tool results, profiles, attachment metadata and extracted text. SQLite may also maintain WAL and shared-memory files.
- `attachments/<uuid>.bin` stores originals. Remove unwanted pending files from the composer. Deleting a conversation also removes its files.
- `config.json` stores non-secret settings. The configured API credential is excluded from the backup. **Backups and exports can still contain private text and files.** Protect them accordingly.

For a full backup, finish active requests, avoid changing files during export and download the ZIP from **Système**. Conversation exports include attachment metadata or names, without the original binaries. The SQLite-only backup omits original files and configuration.

To restore, stop Studio, keep the current data directory intact and extract a trusted ZIP into a new empty folder. Point `SPLASH_STUDIO_DATA` at the extracted `data` directory containing `studio.sqlite3`. Restart, check a conversation and download a sample attachment before retiring the old copy. Review the engine URL and credential separately.

The CLI import reads sibling `resultats_splash/` or `test_atomic_splash/resultats_splash/` run directories. Each run needs `metrics.json` and may include `prompt.txt`, `answer.md` and `reasoning.txt`. Reimporting the same resolved path skips an existing chat.

## Limits and troubleshooting

- **Single user, single process.** Studio has no account authentication. Keep it on loopback and use a trusted machine. Do not expose it directly to the internet or run multiple workers against one data directory.
- **No models or connection refused.** Check the engine, port, key and model list. Studio accepts HTTP on `127.0.0.1`, `localhost` or `[::1]` with an explicit port. The Studio and inference ports must be different.
- **Rejected generation.** Disable tools or Vision if unsupported. Some servers ignore or reject Splash-specific sampling and reasoning fields. Reasoning visibility and exact metrics depend on what the engine returns. A stalled model read times out after five minutes. Stopping a request cannot guarantee immediate cancellation inside the engine.
- **Context.** Studio retains full history locally and sends up to 60 recent non-error messages plus the new turn. This count does not guarantee a fit within the model's token window. History loads in pages of 100 by default.
- **Files.** Up to six per turn, 8 MiB each. Text, code, PDF, DOCX, JPEG, PNG, GIF and WebP are supported. Extraction is capped at 48,000 characters per document and the combined inline file summary at 85,000 characters. PDFs must be unencrypted and at most 160 pages. There is no OCR.
- **Research.** Search providers can fail or rate-limit requests. Direct page reads require public HTTPS on port 443 and reject redirects. DNS checks are not a network sandbox. The model gets up to 12 structured tool calls over 12 research rounds, with a separate optional prefetch and up to two final synthesis attempts. External MCP servers are not automatically imported.

## Development and verification

Run the server tests from the project root. They use temporary storage and simulated model and retrieval responses.

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m pip check
node --check web/app.js
```

Node.js is optional and used here for syntax checking. The optional browser test uses Playwright, the actual frontend and FastAPI routes, a temporary database and a mocked inference transport.

```sh
.venv/bin/python -m pip install playwright
.venv/bin/python -m playwright install chromium
.venv/bin/python tests/browser_smoke.py
```

Set `STUDIO_CHROMIUM` to an existing Chrome or Chromium executable to use it instead of downloading Chromium. The test prints its temporary screenshot directory. It covers draft isolation, attachment recovery, failed sends, streaming, inspector navigation and six viewport sizes.

See [third-party notices](THIRD_PARTY_NOTICES.md) for bundled libraries and their licenses.
