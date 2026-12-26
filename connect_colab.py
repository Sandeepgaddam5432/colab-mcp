#!/usr/bin/env python3
"""Register / refresh the Colab MCP endpoint in Kelivo.

    python3 connect_colab.py https://xxxx-yyyy.trycloudflare.com/mcp
    python3 connect_colab.py https://xxxx-yyyy.trycloudflare.com     # /mcp added automatically
"""
import json
import subprocess
import sys

TOKEN = "colab-YQqMMHFVcgN6neHY2m1fLc_T"
NAME = "colab"


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: connect_colab.py <tunnel-url>")
        return 2
    url = sys.argv[1].strip().rstrip("/")
    if not url.startswith("http"):
        url = "https://" + url
    if not url.endswith("/mcp"):
        url += "/mcp"
    headers = json.dumps({"Authorization": f"Bearer {TOKEN}"})

    set_cmd = ["kelivo", "mcp", "set", NAME, "--transport", "http", "--url", url, "--headers", headers]
    add_cmd = ["kelivo", "mcp", "add", "--name", NAME, "--enabled", "true",
               "--transport", "http", "--url", url, "--headers", headers]

    r = subprocess.run(set_cmd, capture_output=True, text=True)
    if r.returncode != 0:
        r = subprocess.run(add_cmd, capture_output=True, text=True)
    print(r.stdout.strip())
    if r.stderr.strip():
        print(r.stderr.strip())
    print(f"[connect_colab] {NAME} -> {url} (exit {r.returncode})")
    return r.returncode


if __name__ == "__main__":
    raise SystemExit(main())
