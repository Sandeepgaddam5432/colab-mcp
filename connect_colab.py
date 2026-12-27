#!/usr/bin/env python3
"""Build the Kelivo MCP config for the Colab tunnel URL + per-session token.

    python3 connect_colab.py https://xxxx-yyyy.trycloudflare.com <TOKEN>

The `kelivo` CLI is only reachable through the in-app kelivo tool (not from
bash), so this script just prints the command the assistant has to run.
"""
import json
import sys

NAME = "colab"


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: connect_colab.py <tunnel-url> <token>")
        return 2
    url = sys.argv[1].strip().rstrip("/")
    token = sys.argv[2].strip()
    if not url.startswith("http"):
        url = "https://" + url
    if not url.endswith("/mcp"):
        url += "/mcp"
    headers = json.dumps({"Authorization": f"Bearer {token}"})
    print(f"kelivo mcp set {NAME} --transport http --url {url} --headers '{headers}'")
    print("# if it does not exist yet:")
    print(f"kelivo mcp add --name {NAME} --enabled true --transport http --url {url} --headers '{headers}'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
