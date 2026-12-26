#!/usr/bin/env python3
"""
colab_mcp_server.py
Turns a Google Colab runtime (or any Linux box) into an MCP server.

    COLAB_MCP_TOKEN=secret python colab_mcp_server.py            # local only
    COLAB_MCP_TOKEN=secret python colab_mcp_server.py --tunnel   # + cloudflared public URL

Endpoint: http://127.0.0.1:8765/mcp  (header: Authorization: Bearer <token>)
"""
from __future__ import annotations

import argparse
import ast
import asyncio
import contextlib
import io
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

try:
    from fastmcp import FastMCP
except Exception:  # pragma: no cover
    print("fastmcp missing ->  pip install -q fastmcp")
    raise

PORT = int(os.environ.get("COLAB_MCP_PORT", "8765"))
TOKEN = os.environ.get("COLAB_MCP_TOKEN", "")
WORKDIR = Path(os.environ.get("COLAB_MCP_WORKDIR", "/content" if os.path.isdir("/content") else os.getcwd()))
MAX_OUT = 20000  # chars of tool output sent back to the model

mcp = FastMCP(
    name="colab",
    instructions=(
        "Tools that run on a Google Colab runtime (big RAM / GPU). "
        "Use run_python for Python work (state persists between calls in one shared namespace), "
        "run_shell for bash/ffmpeg/git, pip_install for packages, and the file tools for data in /content. "
        "Prefer this server over the phone for anything heavy (renders, ML, video, big downloads)."
    ),
)

# --------------------------------------------------------------------------- #
# code execution namespace (persists across tool calls)
# --------------------------------------------------------------------------- #
_NS: dict = {"__name__": "__main__", "__file__": "<colab_cell>"}
_EXEC_LOCK = threading.Lock()


def _trim(text: str, limit: int = MAX_OUT) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    head = text[: limit // 2]
    tail = text[-(limit // 2):]
    return f"{head}\n…[truncated {len(text) - limit} chars]…\n{tail}"


def _exec_in_namespace(code: str) -> str:
    """exec() the code in the shared namespace, capture stdout/stderr, return output."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            tree = ast.parse(code, "<colab>", "exec")
            last = None
            if tree.body and isinstance(tree.body[-1], ast.Expr):
                last = ast.Expression(tree.body.pop().value)
            exec(compile(tree, "<colab>", "exec"), _NS)
            if last is not None:
                value = eval(compile(last, "<colab>", "eval"), _NS)
                if value is not None:
                    print(repr(value))
        except SystemExit as exc:  # don't let user code kill the kernel
            print(f"[SystemExit {exc.code}]")
        except BaseException:
            traceback.print_exc()
    return buf.getvalue()


def _run_with_timeout(code: str, timeout: int) -> str:
    if not _EXEC_LOCK.acquire(blocking=False):
        return "busy: the previous run_python call is still executing"
    result: list[str] = []
    done = threading.Event()

    def target() -> None:
        try:
            result.append(_exec_in_namespace(code))
        finally:
            done.set()
            _EXEC_LOCK.release()

    threading.Thread(target=target, daemon=True).start()
    if not done.wait(timeout):
        return f"⏱ timed out after {timeout}s — the code is still running in the background."
    return _trim(result[0] if result else "(no output)")


# --------------------------------------------------------------------------- #
# MCP tools
# --------------------------------------------------------------------------- #
@mcp.tool
async def run_python(code: str, timeout: int = 120) -> str:
    """Execute Python on the Colab runtime. Variables persist between calls.
    stdout/stderr and the value of the last expression are returned."""
    return await asyncio.to_thread(_run_with_timeout, code, int(timeout))


@mcp.tool
async def run_shell(command: str, timeout: int = 300, cwd: str = "") -> str:
    """Execute a bash command on the Colab runtime (ffmpeg, git, curl, ...)."""
    def _go() -> str:
        try:
            p = subprocess.run(
                command,
                shell=True,
                executable="/bin/bash",
                cwd=cwd or str(WORKDIR),
                capture_output=True,
                text=True,
                timeout=int(timeout),
            )
        except subprocess.TimeoutExpired:
            return f"⏱ timed out after {timeout}s"
        out = p.stdout or ""
        if p.stderr:
            out += ("\n[stderr]\n" if out else "[stderr]\n") + p.stderr
        out += f"\n[exit {p.returncode}]"
        return _trim(out)
    return await asyncio.to_thread(_go)


@mcp.tool
async def pip_install(packages: str) -> str:
    """pip install packages into the Colab runtime, e.g. 'opencv-python-headless pillow'."""
    def _go() -> str:
        p = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", *packages.split()],
            capture_output=True, text=True, timeout=900,
        )
        out = (p.stdout or "") + (("\n" + p.stderr) if p.stderr else "")
        return _trim(f"[exit {p.returncode}] {out.strip() or 'ok'}")
    return await asyncio.to_thread(_go)


@mcp.tool
async def system_info() -> str:
    """RAM / CPU / GPU / disk / python info of the Colab runtime."""
    def _go() -> str:
        info: dict = {
            "host": platform.node(),
            "python": sys.version.split()[0],
            "cpu_count": os.cpu_count(),
            "arch": platform.machine(),
        }
        try:
            mem = {}
            for line in open("/proc/meminfo"):
                k, v = line.split(":", 1)
                mem[k] = v.strip()
            info["mem_total"] = mem.get("MemTotal")
            info["mem_available"] = mem.get("MemAvailable")
        except Exception:
            pass
        try:
            du = shutil.disk_usage(str(WORKDIR))
            info["disk_free_gb"] = round(du.free / 1e9, 1)
            info["disk_total_gb"] = round(du.total / 1e9, 1)
        except Exception:
            pass
        try:
            smi = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total,memory.used", "--format=csv"],
                capture_output=True, text=True, timeout=10,
            )
            info["gpu"] = smi.stdout.strip() if smi.returncode == 0 else "none"
        except Exception:
            info["gpu"] = "none"
        info["cwd"] = str(WORKDIR)
        return "\n".join(f"{k}: {v}" for k, v in info.items())
    return await asyncio.to_thread(_go)


@mcp.tool
async def list_files(path: str = "", depth: int = 1) -> str:
    """List files/folders on the Colab runtime (default: /content)."""
    def _go() -> str:
        root = Path(path) if path else WORKDIR
        if not root.exists():
            return f"not found: {root}"
        lines: list[str] = []
        def walk(p: Path, d: int) -> None:
            try:
                entries = sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name))
            except Exception as exc:
                lines.append(f"{p}  (error: {exc})")
                return
            for e in entries[:200]:
                try:
                    if e.is_dir():
                        lines.append(f"{e}/")
                        if d > 1:
                            walk(e, d - 1)
                    else:
                        lines.append(f"{e}  ({e.stat().st_size / 1e6:.2f} MB)")
                except Exception:
                    lines.append(str(e))
        walk(root, max(1, int(depth)))
        return _trim("\n".join(lines) or "(empty)")
    return await asyncio.to_thread(_go)


@mcp.tool
async def read_file(path: str, max_chars: int = 20000) -> str:
    """Read a text file from the Colab runtime."""
    def _go() -> str:
        p = Path(path)
        if not p.exists():
            return f"not found: {path}"
        try:
            return _trim(p.read_text(errors="replace"), int(max_chars))
        except Exception as exc:
            return f"error: {exc}"
    return await asyncio.to_thread(_go)


@mcp.tool
async def write_file(path: str, content: str) -> str:
    """Write a text file on the Colab runtime (parent folders are created)."""
    def _go() -> str:
        try:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
            return f"wrote {p} ({len(content)} chars)"
        except Exception as exc:
            return f"error: {exc}"
    return await asyncio.to_thread(_go)


@mcp.tool
async def download_file(url: str, dest: str = "") -> str:
    """Download a URL to the Colab runtime (default dest: /content/<filename>)."""
    def _go() -> str:
        name = dest or str(WORKDIR / (os.path.basename(url.split("?")[0]) or "download.bin"))
        Path(name).parent.mkdir(parents=True, exist_ok=True)
        p = subprocess.run(
            ["curl", "-fL", "--retry", "2", "-o", name, url],
            capture_output=True, text=True, timeout=900,
        )
        if p.returncode != 0:
            return f"download failed ({p.returncode}): {p.stderr.strip()[:500]}"
        return f"saved {name} ({os.path.getsize(name) / 1e6:.1f} MB)"
    return await asyncio.to_thread(_go)


# --------------------------------------------------------------------------- #
# auth middleware + tunnel
# --------------------------------------------------------------------------- #
def _make_asgi_app():
    """FastMCP app wrapped with a bearer-token check."""
    inner = mcp.http_app(path="/mcp")
    expected = f"Bearer {TOKEN}".encode()

    async def app(scope, receive, send):
        if scope["type"] == "http":
            headers = {k.lower(): v for k, v in scope.get("headers", [])}
            if headers.get(b"authorization", b"") != expected:
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"text/plain")]})
                await send({"type": "http.response.body", "body": b"unauthorized"})
                return
        await inner(scope, receive, send)

    app.lifespan = getattr(inner, "lifespan", None)  # uvicorn: keep FastMCP lifespan
    return app


def _find_cloudflared() -> str | None:
    exe = shutil.which("cloudflared")
    if exe:
        return exe
    for cand in ("/usr/local/bin/cloudflared", "/usr/bin/cloudflared", str(WORKDIR / "cloudflared")):
        if os.path.exists(cand):
            return cand
    return None


def start_tunnel(local_url: str) -> str:
    """Start a cloudflared quick tunnel, print + return the public URL."""
    exe = _find_cloudflared()
    if not exe:
        print("cloudflared not found — download it first")
        return ""
    proc = subprocess.Popen(
        [exe, "tunnel", "--url", local_url, "--no-autoupdate", "--protocol", "http2"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
    )
    url = ""

    def pump() -> None:
        nonlocal url
        pattern = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
        for line in proc.stdout:  # type: ignore[union-attr]
            m = pattern.search(line)
            if m and not url:
                url = m.group(0)
                banner(url)
            if "error" in line.lower() or "failed" in line.lower():
                print("[cloudflared]", line.rstrip())

    threading.Thread(target=pump, daemon=True).start()
    for _ in range(60):  # wait up to 30 s for the URL
        if url:
            return url
        time.sleep(0.5)
    print("tunnel URL not detected in 30s — see cloudflared output above")
    return ""


def banner(url: str) -> None:
    bar = "=" * 64
    print("\n".join([
        "", bar,
        " COLAB MCP IS READY".center(64),
        bar,
        f" MCP URL : {url + '/mcp' if url else '(local only)'}",
        f" LOCAL   : http://127.0.0.1:{PORT}/mcp",
        f" TOKEN   : {TOKEN}",
        bar,
        " Keep this cell running & keep the Colab tab open.",
        " Send the URL to the assistant so it can update Kelivo.",
        "", "",
    ]), flush=True)


# --------------------------------------------------------------------------- #
def main() -> None:
    global TOKEN
    ap = argparse.ArgumentParser()
    ap.add_argument("--tunnel", action="store_true", help="also start a cloudflared quick tunnel")
    ap.add_argument("--port", type=int, default=PORT)
    args = ap.parse_args()

    if not TOKEN:
        import secrets
        TOKEN = secrets.token_urlsafe(24)
        print(f"[warn] COLAB_MCP_TOKEN not set, generated: {TOKEN}")

    try:
        os.makedirs(WORKDIR, exist_ok=True)
        os.chdir(WORKDIR)
    except Exception:
        pass

    app = _make_asgi_app()

    # Colab / Jupyter kernels sometimes already have a running event loop
    try:
        import nest_asyncio
        nest_asyncio.apply()
    except Exception:
        pass

    public = ""
    if args.tunnel:
        # start tunnel once the port is listening
        def _later() -> None:
            for _ in range(60):
                try:
                    with socket.create_connection(("127.0.0.1", args.port), timeout=1):
                        break
                except OSError:
                    time.sleep(0.5)
            url = start_tunnel(f"http://127.0.0.1:{args.port}")
            banner(url)
        threading.Thread(target=_later, daemon=True).start()
    else:
        banner("")

    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
