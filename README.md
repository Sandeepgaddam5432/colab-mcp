# Colab MCP 🚀

Turn a **Google Colab** runtime into an **MCP server** so a phone assistant (Kelivo) can run heavy Python / shell work on Colab's RAM + GPU instead of the phone.

```
phone assistant  ──HTTPS──▶  trycloudflare.com  ──▶  cloudflared  ──▶  FastMCP (Colab VM)  ──▶  your code
```

## Quick start

1. Open the notebook in Colab:

   https://colab.research.google.com/github/Sandeepgaddam5432/colab-mcp/blob/main/colab_mcp.ipynb

2. `Runtime ▸ Run all` (mobile browser: ⋮ menu ▸ Run all).
3. Wait ~20–40 s. The last cell prints:

   ```
   ================================================================
                          COLAB MCP IS READY
   ================================================================
    MCP URL : https://xxxx-xxxx.trycloudflare.com/mcp
    LOCAL   : http://127.0.0.1:8765/mcp
    TOKEN   : <random per-session token>
   ================================================================
   ```
4. Copy the `MCP URL` and `TOKEN`, send both to the assistant. It registers / updates the Kelivo MCP entry:

   ```
   kelivo mcp add --name colab --transport http \
     --url https://xxxx-xxxx.trycloudflare.com/mcp \
     --headers '{"Authorization":"Bearer <TOKEN>"}'
   ```

Keep the Colab tab open + the last cell running. If the runtime dies, `Run all` again and send the new URL + new token (both are random per session).

## Tools exposed

| tool | what it does |
|---|---|
| `run_python(code, timeout=120)` | exec Python in a persistent namespace (variables survive between calls) |
| `run_shell(command, timeout=300, cwd="")` | bash on the Colab VM (ffmpeg, git, curl …) |
| `pip_install(packages)` | `pip install` packages |
| `system_info()` | RAM / CPU / GPU / disk info |
| `list_files(path, depth)` | list files under `/content` |
| `read_file(path, max_chars)` | read a text file |
| `write_file(path, content)` | create/overwrite a text file |
| `download_file(url, dest)` | download a URL into the VM |

## Files

- `colab_mcp.ipynb` — notebook (setup + writes the server file + runs it)
- `colab_mcp_server.py` — the FastMCP server + cloudflared quick-tunnel launcher
  (can also be run anywhere: `COLAB_MCP_TOKEN=secret python colab_mcp_server.py --tunnel`)

## Auth / credentials

- **No GCP credentials are needed.** No service-account JSON, no OAuth client secret, no API key: the only Google auth in the loop is your normal Colab browser login (Google OAuth). The MCP endpoint is protected by the random bearer token printed in the notebook.
- If notebook code needs Google APIs (Drive, GCS), run the optional cell **before** the last cell: `auth.authenticate_user()` (Colab OAuth popup, keyless) and/or `drive.mount('/content/drive')`.
- Keep secrets in **Colab Secrets** (🔑 icon in the left sidebar) and read them with `userdata.get('NAME')` — not pasted into cells, and not in phone env vars.

## Notes / limits

- **Free Colab is not an always-on server**: idle ≈ 90 min, max session ≈ 12 h, and the VM can be recycled any time. Runtime dies → Run all again → new URL.
- **Token**: every request must send `Authorization: Bearer <TOKEN>`; the token is random per session (generated in the last notebook cell, never stored in the repo) and dies with the runtime. Anything without it gets `401`.
- **Files** live in `/content` and are lost when the runtime dies — mount Drive (`drive.mount('/content/drive')`, commented line in the last cell) or push results to GitHub/Drive if you need to keep them.
- **Colab ToS**: use it for interactive compute you are working on (the same thing Google's own `googlecolab/colab-mcp` does). Don't turn it into an always-on public service.
- **Stable URL** (optional): a `trycloudflare.com` URL changes every session. For a fixed hostname use a named Cloudflare tunnel (`cloudflared tunnel run --token …`) or `ngrok http --url=<your-free-static-domain> 8765`.
