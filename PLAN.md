# Colab MCP — capabilities & strong plan

## 0) What MCP gives us (spec-level)

Server-side primitives

| primitive | what it is | do we use it? |
|---|---|---|
| **Tools** | model-callable functions (`tools/list`, `tools/call`) | ✅ main path (8 tools today) |
| **Resources** | read-only data the client can pull (files, docs) | ⏳ phase 2 (`colab://` files, recipes) |
| **Prompts** | reusable prompt templates | ⏳ phase 2 (recipes) |
| **Sampling** | server asks the *client's* LLM to think | ❌ Kelivo client support unknown |
| **Elicitation** | server asks the user mid-call | ❌ same |
| **Roots** | client tells server its filesystem roots | ❌ not relevant (remote VM) |
| **Logging / progress / cancel** | `ctx.info()`, `ctx.report_progress()` | ⏳ phase 1 (job logs) |
| **Structured output** | typed JSON results + `outputSchema` | ⏳ phase 2 |
| **Tool annotations** | `readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint` | ⏳ phase 2 |
| **Transports** | stdio, streamable HTTP, SSE (legacy) | ✅ streamable HTTP over Cloudflare tunnel |
| **Auth** | OAuth 2.1 for HTTP transports | ➖ replaced by per-session bearer token |
| **Tasks (experimental)** | long-running ops with task ids | ⏳ phase 1 = our own job system |

Kelivo side (`kelivo mcp`): `http` / `sse` / `stdio` transports, custom headers, `enabled` flag.
Tools are the surface that the chat loop actually consumes; resources/prompts/sampling may not be
surfaced by the client — worth testing before relying on them.

## 1) What the Colab MCP can do today (8 tools)

- `run_python(code, timeout=120)` — persistent namespace, stdout/stderr + last expression, output capped 20 KB
- `run_shell(command, timeout=300, cwd="")` — bash on the Colab VM
- `pip_install(packages)` — pip install
- `system_info()` — RAM / CPU / GPU / disk
- `list_files(path, depth)` / `read_file(path)` / `write_file(path, content)` / `download_file(url, dest)`
- Auth: `Authorization: Bearer <per-session token>` (401 otherwise); HTTPS via cloudflared quick tunnel
- Limits: 1 session, exec lock = 1 code run at a time, no job queue, `/content` wiped on runtime death,
  URL + token change every session, phone ↔ VM big-file transfer not solved yet.

## 2) Strong plan

### Phase 0 — connect (2 min)
1. Colab → `Run all` → wait 20–40 s
2. copy `MCP URL` + `TOKEN` → assistant runs
   `kelivo mcp set colab --transport http --url <url>/mcp --headers '{"Authorization":"Bearer <token>"}'`
3. smoke test: `system_info()` → `run_python("print(2**64)")`

### Phase 1 — offload engine (the real upgrade)
- **Job system**: `job_start(kind, code|command) -> job_id`, `job_status(job_id)`, `job_logs(job_id, tail)`,
  `job_kill(job_id)` → long ffmpeg/sculta/training runs don't die on the 120 s/300 s timeout.
- **Artifacts**: `save_artifact(path, name)` → `/content/out/` + optional upload to Drive / GitHub
  → phone gets a path + link, never the bytes.
- **Big-file bridge**: `upload_to_github(path, repo, dir)` / `pull_from_github(repo, path)` so phone
  and VM share files through GitHub (phone is the only side with the token).
- **Progress + logs** via MCP `ctx.info()` / `ctx.report_progress()`.
- **Env snapshot** tool: what is installed / free RAM / GPU state before heavy runs.

### Phase 2 — MCP-native polish
- Resources: `colab://recipes/*.md` (render, train, scrape), `colab://files/...` for text files.
- Prompts: `render_sculta_video`, `train_model`, `download_media`.
- Tool annotations (read-only vs destructive) + JSON structured outputs.
- Keep tool descriptions short (token budget) — 8 → ~12 tools max.

### Phase 3 — real pipelines on Colab
- sculta (Rust) x86_64 build in the VM → frame render
- sculta-youtube pipeline: Node + `@napi-rs/canvas` + `imageio-ffmpeg` + numpy music → mp4
- output → Drive/GitHub → phone only orchestrates and posts
- expected win: phone RAM usage stays ~0, renders use Colab's 12.7 GB + T4

### Phase 4 — always-on feel
- Stable hostname (ngrok free static domain **or** named Cloudflare tunnel token in Colab Secrets)
  → URL stops changing; token stays per-session.
- One-cell "reconnect" that re-prints the URL/token.
- Watchdog: if the tunnel dies, restart it inside the notebook.

## 3) Security rules we keep
- per-session random bearer token (never in the repo), HTTPS only, no inbound port on the VM
- no Google credentials on the phone; Drive/GCS only via keyless `auth.authenticate_user()`
- Drive mount optional; unmount when not needed
- output truncated to 20 KB; timeouts on every call
- Colab ToS: interactive compute for our own work, not an always-on public service
