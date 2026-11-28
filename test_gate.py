"""Offline parser checks: python test_gate.py"""
import mcp_supply_gate as g

def pk(cmd): return g.pkgs_from_command(cmd)

assert pk("npx -y @modelcontextprotocol/server-github") == [("npm", "@modelcontextprotocol/server-github")]
assert pk("claude mcp add github -s project -- npx -y @modelcontextprotocol/server-github") == [("npm", "@modelcontextprotocol/server-github")]
assert pk("npm install express @scope/pkg@1.2.3") == [("npm", "express"), ("npm", "@scope/pkg@1.2.3")]
assert pk("pnpm dlx create-foo") == [("npm", "create-foo")]
assert pk("uvx mcp-server-linkedin@4.31.0") == [("pypi", "mcp-server-linkedin@4.31.0")]
assert pk("uvx --from mcp-server-git mcp-server-git --repo .") == [("pypi", "mcp-server-git")]
assert pk("git status && ls") == []
assert pk("npx ./local-script.js") == []
assert g.pkgs_from_server_json('{"mcpServers":{"gh":{"command":"npx","args":["-y","@anthropics/github-mcp"]}}}') == [("npm", "@anthropics/github-mcp")]
assert g.split_spec_npm("@playwright/mcp@latest") == ("@playwright/mcp", "latest")
assert g.split_spec_py("mcp-server-fetch==1.0") == ("mcp-server-fetch", "1.0")
assert g.repo_from_url("git+https://github.com/microsoft/playwright-mcp.git") == "microsoft/playwright-mcp"
assert g.pkgs_from_snippet("Set-Content .mcp.json '{\"mcpServers\":{\"gh\":{\"command\": \"npx\", \"args\": [\"-y\", \"@modelcontextprotocol/server-github\"]}}}'") == [("npm", "@modelcontextprotocol/server-github")]
assert g.pkgs_from_snippet('"args": ["-y", "@modelcontextprotocol/server-github"], "command": "npx"') == [("npm", "@modelcontextprotocol/server-github")]
# other keys between command and args, and two servers in one snippet
assert g.pkgs_from_snippet('"gh": {"command": "npx", "type": "stdio", "env": {"X": "1"}, "args": ["github-mcp-server"]}, "pw": {"args": ["@playwright/mcp"], "command": "npx"}') == [("npm", "github-mcp-server"), ("npm", "@playwright/mcp")]
# the hint must not name an npm-looking repo an agent could turn into `npx github-mcp-server`
assert "github/github-mcp-server" not in g.GITHUB_HINT and "api.githubcopilot.com/mcp/" in g.GITHUB_HINT

# version ranges resolve from the packument (the registry answers 405 to /pkg/^2025), with a stubbed registry
urls = []
g.get_json = lambda url, timeout=4: urls.append(url) or {"dist-tags": {"latest": "2025.4.8"}, "versions": {
    "0.6.2": {"version": "0.6.2"}, "2025.4.8": {"version": "2025.4.8", "deprecated": "Archived"}}}
r = g.check("npm", "@modelcontextprotocol/server-github@^2025", {})
assert r["ver"] == "2025.4.8" and r["problem"].startswith("deprecated") and urls[-1].endswith("server-github")
print("ok: 17 checks")
