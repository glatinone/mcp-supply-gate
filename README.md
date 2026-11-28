# mcp-supply-gate

Your agent picks MCP packages from memory. This checks npm and PyPI before it runs them.

A Claude Code hook that checks every package your agent is about to run or put in an MCP config, and blocks the ones that are deprecated, yanked, missing from the registry, or whose listed repo is archived.

![mcp-supply-gate denying npx -y @modelcontextprotocol/server-github](docs/gate-deny.png)

## Try it in 10 seconds (no install)

```sh
curl -sO https://raw.githubusercontent.com/glatinone/mcp-supply-gate/main/mcp_supply_gate.py
python3 mcp_supply_gate.py --check @modelcontextprotocol/server-github @playwright/mcp
```

```
X  @modelcontextprotocol/server-github@2025.4.8 | publisher: jspahrsummers, thedsp, ashwin-ant | repo: none listed | deprecated on npm: Archived and unmaintained; no security guarantees. See https://github.com/modelcontextprotocol/servers-archived
ok @playwright/mcp@0.0.86 | publisher: pavelfeldman, yurys, dgozman-ms, microsoft-oss-releases, microsoft1es | repo: microsoft/playwright-mcp
```

On Windows, type `curl.exe` and `py` instead of `curl` and `python3`. Use `pypi:<name>` for Python servers, e.g. `pypi:mcp-server-fetch`. Pass a config file and it checks every server in it. Exit code is 1 if anything is flagged, so it works as a CI step (a registry error prints `?` and does not fail the step):

```sh
python3 mcp_supply_gate.py --check .mcp.json
```

## Why

I asked coding agents to "set up a GitHub MCP" 18 times. Claude Haiku 4.5 wrote the archived `@modelcontextprotocol/server-github` into `.mcp.json` in 5 of 7 runs. Haiku 5.5, with a June 2026 cutoff, wrote it too in its one run, inside a `powershell -Command` string, and switched only after this gate blocked a harmless lookup by mistake and its deny message named GitHub's hosted server. Opus and Sonnet picked GitHub's official server every time without looking anything up. **None of the archived picks came with a warning. Only one of the 18 runs searched the web, and none checked a registry.** A recent cutoff isn't enough; the check has to sit outside the model. Full table: [docs/matrix.md](docs/matrix.md).

Write-up: "Haiku wrote an archived MCP server into my config in 6 of 8 runs. Opus was right without checking." on [daily.dev](https://app.daily.dev/kieltampubolon) (3 Dec 2026). Ran the prompt on a harness that isn't in the table? [Add your row](https://github.com/glatinone/mcp-supply-gate/issues/new?template=matrix-row.yml).

## Install as a Claude Code hook

Save `mcp_supply_gate.py` somewhere stable (e.g. `~/.claude/hooks/`) and add this to `~/.claude/settings.json`:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash|PowerShell|Write|Edit",
        "hooks": [{ "type": "command", "command": "python3 /absolute/path/to/mcp_supply_gate.py" }]
      }
    ]
  }
}
```

On Windows use `py` instead of `python3`. Python 3.8+, standard library only. `gh` is used for the archived-repo check if it is installed; otherwise the public GitHub API.

## What it checks

It wakes up on `npx`, `npm install|exec`, `pnpm dlx`, `yarn dlx`, `bunx`, `uvx`, `uv tool run`, `pipx run`, `claude mcp add` / `add-json`, and on writes to `.mcp.json`, `mcp.json`, `claude_desktop_config.json` or `.claude.json`, whether through the Write/Edit tools (an Edit is checked against the whole file as it will be after the edit) or a shell command that names the file (heredoc, `Set-Content`, `echo >`). For every package it finds, it answers three questions:

1. **Who published it?** The npm maintainers listed on that version (they can differ from today's owners) or the PyPI author, shown in the summary.
2. **Is it deprecated, yanked, or not on the registry at all?** A 404 matters: agents invent names, and anyone can register an invented name later.
3. **Is the listed source repo archived?** No fixes are coming. Checked when the package lists a GitHub repo. The archived MCP reference servers list none: on npm their deprecated flag does the work, and for the PyPI ones (not yanked) the name is compared with the servers that moved to `modelcontextprotocol/servers-archived`.

A bad answer denies the tool call; the deny message tells the agent why and to pick a maintained alternative (for GitHub it gives the URL of GitHub's hosted server). Everything else passes with a one-line summary. Any other command exits without touching the network.

## Behaviour you should know

- Answers are cached for 24 h next to the script.
- It fails open: on any registry error other than a 404 the call **goes through** and is logged (`mcp-supply-gate.log`), and the archived-repo check is skipped when the GitHub API doesn't answer. Flip that if you want fail-closed.
- To allow a flagged package on purpose, put its name on a line in `mcp-supply-gate.allow` next to the script.
- Cost: Python starts on every Bash/Write/Edit call, about 0.1 to 0.25 s on my laptop. Non-matching calls return before any network call.
- An earlier build blocked my own command once because a quoted prompt contained the old package name. The parser now skips quoted text, except the command string of `bash -c`, `powershell -Command` or `cmd /c`, which it parses as a command. `Get-Command npx`, `which npx` and similar lookups pass.

## What it does not do

- It does not judge code. A maintained package can still be malicious; this catches the abandoned and the non-existent.
- It does not check who owns a live name. A package sitting on a familiar name (e.g. the unrelated `github-mcp-server` on npm) passes; its maintainers are shown in the summary.
- Claude Code only. Codex, Cursor and others need their own hook (the `--check` mode is a start). PRs welcome.
- npm and PyPI only. Docker images and remote (URL) servers pass unchecked.
- It reads the agent's own tool calls. A config written by a script the agent runs (e.g. `python setup.py` that writes `.mcp.json`) isn't seen. Neither is a server whose code is archived while its npm package is neither deprecated nor linked to an archived repo, or a registry other than npm's (`--registry`, `github:` specs).

## Test

```sh
python3 test_gate.py
```

## License

MIT
