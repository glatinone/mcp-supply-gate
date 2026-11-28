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
print("ok: 13 parser checks")
