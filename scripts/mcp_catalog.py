"""Read local MCP metadata only. Never copy launch commands, headers or keys."""
import json
import os
from pathlib import Path
import re
import sys
import tomllib
from urllib.parse import urlsplit


def endpoint(entry):
    if not isinstance(entry, dict) or entry.get("disabled") or entry.get("enabled") is False:
        return
    if any(k in entry for k in ("headers", "auth", "http_headers", "env_http_headers",
                                "bearer_token_env_var", "command", "oauth")):
        return
    try:
        url = urlsplit(entry.get("url", ""))
        if (url.scheme == "http" and url.hostname in ("127.0.0.1", "localhost") and url.port
                and not url.username and not url.password and not url.query and not url.fragment
                and url.path in ("", "/", "/mcp", "/mcp/")):
            return f"http://127.0.0.1:{url.port}{url.path}"
    except (ValueError, AttributeError, TypeError):
        pass


def catalog(home, project, agent):
    sources = [(agent/"mcp.json", "Pi"), (project/".pi/mcp.json", "Pi project"),
               (home/".codex/config.toml", "Codex"), (home/".cursor/mcp.json", "Cursor"),
               (home/".claude.json", "Claude"), (project/".vscode/mcp.json", "VS Code")]
    rows = []
    for file, origin in sources:
        try:
            if not file.is_file() or file.stat().st_size > 1048576:
                continue
            text = file.read_text("utf-8-sig")
            doc = tomllib.loads(text) if file.suffix == ".toml" else json.loads(text)
            entries = doc.get("mcp_servers", doc.get("mcpServers", doc.get("servers", {})))
            for name, entry in entries.items():
                if re.fullmatch(r"[\w.-]{1,80}", name, re.ASCII):
                    rows.append(dict(name=name, source=origin, url=endpoint(entry)))
                if len(rows) >= 100:
                    raise ValueError("Too many MCP entries for automatic selection")
        except (OSError, AttributeError, json.JSONDecodeError, tomllib.TOMLDecodeError, UnicodeError):
            if origin.startswith("Pi"):
                raise ValueError("Check Pi MCP configuration before connecting")
    return rows


if __name__ == "__main__":
    home = Path.home()
    print(json.dumps(catalog(home, Path(sys.argv[1]), Path(os.environ.get("PI_CODING_AGENT_DIR",home/".pi/agent")))))
