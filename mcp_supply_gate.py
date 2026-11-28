"""mcp-supply-gate: PreToolUse hook (Bash, PowerShell, Write, Edit).

Before an agent runs npx / npm install / uvx / pnpm dlx / bunx / `claude mcp add`, or writes an MCP config file,
answer the three approval questions for every package it names:
  1. who publishes it (npm maintainers / PyPI author)
  2. is it deprecated (npm `deprecated`) or yanked (PyPI), or missing from the registry entirely
  3. is its source repo archived (gh api repos/<o>/<r> .archived)
Deprecated, yanked, missing or archived -> deny with the reason. Everything else passes with a one-line summary.
Results are cached 24 h. Network errors fail open and are logged.
Allowlist: one package name per line in mcp-supply-gate.allow next to this file.
CLI: python mcp_supply_gate.py --check <package> [...]   (npm by default, pypi:<name> for PyPI)
"""
import json, os, re, shlex, subprocess, sys, time, urllib.request, urllib.error, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, ".mcp-supply-gate-cache.json")
LOG = os.path.join(HERE, "mcp-supply-gate.log")
ALLOW = os.path.join(HERE, "mcp-supply-gate.allow")
TTL = 24 * 3600
# The allowlist is for humans; telling the agent about it invites it to allowlist its own pick.
HINT = "Pick a maintained alternative and tell the user why."
# Naming GitHub's repo here once led an agent to `npx github-mcp-server`, an unrelated npm package; give only the URL.
GITHUB_HINT = (' For GitHub use the hosted server, not an npm package: {"type": "http", "url": "https://api.githubcopilot.com/mcp/"}.'
               " The npm package named github-mcp-server is not GitHub's.")
TRIGGER = re.compile(r"\b(npx|npm|pnpm|bunx|yarn|uvx|uv|pipx|claude)\b", re.I)
SHELLS = ("bash", "sh", "zsh", "powershell", "pwsh", "cmd")
SHELL_CMD_FLAGS = ("-c", "-lc", "-ic", "-command", "/c", "/k")
LOOKUPS = ("get-command", "gcm", "which", "where", "where.exe", "whereis", "type")
CONFIG_FILES = (".mcp.json", "mcp.json", "claude_desktop_config.json", ".claude.json")


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%dT%H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def load_cache():
    try:
        with open(CACHE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def get_json(url, timeout=4):
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "mcp-supply-gate"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


# ---------- package extraction ----------
def split_spec_npm(s):
    if s.startswith("@"):
        name, _, ver = s[1:].partition("@")
        return "@" + name, ver or "latest"
    name, _, ver = s.partition("@")
    return name, ver or "latest"


def split_spec_py(s):
    s = re.sub(r"\[.*?\]", "", s)
    m = re.match(r"^([A-Za-z0-9_.\-]+)\s*(?:==|@)\s*([A-Za-z0-9_.\-+]+)$", s)
    if m:
        return m.group(1), m.group(2)
    m = re.match(r"^([A-Za-z0-9_.\-]+)", s)
    return (m.group(1), "latest") if m else (None, None)


def is_pkg_token(t):
    return t and not t.startswith("-") and not re.match(r"^(\.|/|[A-Za-z]:\\|https?:|git[+:]|file:|github:)", t) and not t.endswith((".tgz", ".js", ".py"))


def pkgs_from_argv(argv):
    """argv = one command's tokens. Returns [(ecosystem, spec)]."""
    out = []
    i, n = 0, len(argv)
    while i < n:
        tok = os.path.basename(argv[i]).lower()
        tok = re.sub(r"\.(cmd|exe|ps1|bat)$", "", tok)
        rest = argv[i + 1:]
        # `Get-Command npx`, `(Get-Command -Name npx ...)`, `$c = gcm npx`: a lookup names a runner, it doesn't run it
        if any(a.lstrip("($").lower() in LOOKUPS for a in argv[max(0, i - 2):i]):
            i += 1
            continue
        if tok in SHELLS:  # bash -c "npx x", powershell -Command "...; npx x", cmd /c npx x: parse the inner command
            k = next((k for k, a in enumerate(rest) if a.lower() in SHELL_CMD_FLAGS), None)
            if k is not None:
                return out + pkgs_from_command(" ".join(rest[k + 1:]))
        if tok in ("npx", "bunx") or (tok in ("pnpm", "yarn") and rest[:1] == ["dlx"]) or (tok == "npm" and rest[:1] in (["exec"], ["x"])):
            j = 1 if tok in ("pnpm", "yarn", "npm") else 0
            while j < len(rest):
                a = rest[j]
                if a in ("-p", "--package") and j + 1 < len(rest):
                    out.append(("npm", rest[j + 1])); j += 2; continue
                if a.startswith("--package="):
                    out.append(("npm", a.split("=", 1)[1])); j += 1; continue
                if a == "--":
                    j += 1; continue
                if a.startswith("-"):
                    j += 1; continue
                if is_pkg_token(a):
                    out.append(("npm", a))
                break
            return out
        if tok in ("npm", "pnpm", "yarn", "bun") and rest[:1] and rest[0] in ("install", "i", "add", "ci"):
            out += [("npm", a) for a in rest[1:] if is_pkg_token(a)]
            return out
        if tok in ("uvx", "pipx") or (tok == "uv" and rest[:2] in (["tool", "run"], ["tool", "install"])):
            r = rest[2:] if tok == "uv" else (rest[1:] if tok == "pipx" and rest[:1] in (["run"], ["install"]) else rest)
            j = 0
            while j < len(r):
                a = r[j]
                if a == "--from" and j + 1 < len(r):
                    out.append(("pypi", r[j + 1])); return out
                if a.startswith("--from="):
                    out.append(("pypi", a.split("=", 1)[1])); return out
                if a.startswith("-"):
                    j += 2 if a in ("--with", "--python", "-p", "--index", "--index-url") else 1; continue
                if is_pkg_token(a):
                    out.append(("pypi", a))
                break
            return out
        i += 1
    return out


def pkgs_from_command(cmd):
    found = []
    for line in cmd.split("\n"):
        try:  # split on ; | && only outside quotes, so a quoted "a && npx x" stays one argument
            lx = shlex.shlex(line, posix=True, punctuation_chars=";|&")
            lx.whitespace_split = True
            toks, parts = list(lx), [[]]
            for t in toks:
                parts.append([]) if t and set(t) <= set(";|&") else parts[-1].append(t)
        except ValueError:
            parts = [p.split() for p in re.split(r"&&|\|\||[;|]", line)]
        for argv in parts:
            found += pkgs_from_argv(argv)
        # claude mcp add-json name '{...}'
        if "add-json" in argv:
            for a in argv:
                if a.strip().startswith("{"):
                    found += pkgs_from_server_json(a)
    return found


def pkgs_from_server_json(text):
    out = []
    try:
        d = json.loads(text)
    except ValueError:
        return out
    servers = d.get("mcpServers") or d.get("servers") or ({"x": d} if "command" in d else {})
    for s in (servers or {}).values():
        if isinstance(s, dict) and s.get("command"):
            out += pkgs_from_argv([s["command"]] + [str(a) for a in s.get("args") or []])
    return out


def pkgs_from_snippet(text):
    """"command" plus its nearest "args" array in partial or embedded JSON, keys in any order."""
    # shortcut: pairs by distance (< 400 chars), not by real JSON object; switch to a tolerant parser if that misfires
    out = []
    arrays = [(m.start(), m.group(1)) for m in re.finditer(r'"args"\s*:\s*\[([^\]]*)\]', text)]
    for m in re.finditer(r'"command"\s*:\s*"([^"]+)"', text):
        near = [a for a in arrays if abs(a[0] - m.start()) < 400]
        args = min(near, key=lambda a: abs(a[0] - m.start()))[1] if near else ""
        out += pkgs_from_argv([m.group(1)] + re.findall(r'"([^"]*)"', args))
    return out


# ---------- registry checks ----------
def gh_archived(owner_repo, cache):
    key = "gh:" + owner_repo.lower()
    c = cache.get(key)
    if c and time.time() - c["t"] < TTL:
        return c["v"]
    v = None
    try:
        r = subprocess.run(["gh", "api", "repos/" + owner_repo, "--jq", ".archived"], capture_output=True, text=True, timeout=6)
        if r.returncode == 0:
            v = r.stdout.strip() == "true"
        elif "Not Found" in r.stderr:
            v = "missing"
    except (OSError, subprocess.TimeoutExpired) as e:
        log(f"gh error {owner_repo}: {e}")
    if v is None:
        try:
            v = bool(get_json("https://api.github.com/repos/" + owner_repo).get("archived"))
        except Exception as e:
            log(f"github api error {owner_repo}: {e}")
            return None
    cache[key] = {"t": time.time(), "v": v}
    return v


def archived_reference(eco, name, cache):
    """True if name is an MCP reference server that moved to servers-archived (PyPI ones aren't yanked and list no repo)."""
    m = re.fullmatch(r"@modelcontextprotocol/server-(.+)" if eco == "npm" else r"mcp-server-(.+)", name.lower())
    if not m:
        return False
    c = cache.get("ref-archived")
    if not (c and time.time() - c["t"] < TTL):
        try:
            ls = lambda r: {e["name"] for e in get_json(f"https://api.github.com/repos/modelcontextprotocol/{r}/contents/src")}
            c = cache["ref-archived"] = {"t": time.time(), "v": sorted(ls("servers-archived") - ls("servers"))}
        except Exception as e:
            log(f"reference-server list error: {e}")
            return False
    return m.group(1) in c["v"] or m.group(1) + "-server" in c["v"]


def repo_from_url(u):
    m = re.search(r"github\.com[/:]([^/\s]+)/([^/\s#?]+?)(?:\.git)?(?:[/#?]|$)", u or "")
    return f"{m.group(1)}/{m.group(2)}" if m else None


def check(eco, spec, cache):
    """Returns dict(name, ver, publisher, problem, repo, archived) or None on network failure."""
    if eco == "npm":
        name, ver = split_spec_npm(spec)
    else:
        name, ver = split_spec_py(spec)
    if not name:
        return None
    key = f"{eco}:{name}@{ver}"
    c = cache.get(key)
    if c and time.time() - c["t"] < TTL:
        return c["v"]
    res = {"eco": eco, "name": name, "ver": ver, "publisher": "?", "problem": None, "repo": None, "archived": None}
    try:
        if eco == "npm":
            base = "https://registry.npmjs.org/" + urllib.parse.quote(name, safe="@")
            if re.fullmatch(r"\d+\.\d+\.\d+(?:[-+].*)?|[A-Za-z][\w.-]*", ver):  # exact version or dist-tag
                d = get_json(base + "/" + urllib.parse.quote(ver))
            else:  # range or partial (^1, ~2.3, 2025, >=0): the registry can't resolve these, so pick from the packument
                doc = get_json(base)
                pre = re.sub(r"^[\^~>=<v\s]+", "", ver).rstrip(".x*")
                vs = [v for v in doc.get("versions") or {} if v.startswith(pre)] if pre else []
                d = doc["versions"][vs[-1] if vs else doc["dist-tags"]["latest"]]
            res["ver"] = d.get("version", ver)
            ms = [m.get("name") for m in d.get("maintainers") or [] if m.get("name")]
            res["publisher"] = ", ".join(ms) or (d.get("_npmUser") or {}).get("name", "?")
            if d.get("deprecated"):
                res["problem"] = "deprecated on npm: " + str(d["deprecated"])[:160]
            rep = d.get("repository")
            res["repo"] = repo_from_url(rep.get("url") if isinstance(rep, dict) else rep)
        else:
            url = f"https://pypi.org/pypi/{name}/json" if ver == "latest" else f"https://pypi.org/pypi/{name}/{ver}/json"
            d = get_json(url)
            info = d.get("info") or {}
            res["ver"] = info.get("version", ver)
            res["publisher"] = info.get("author") or info.get("maintainer") or info.get("author_email") or info.get("maintainer_email") or "?"
            if info.get("yanked"):
                res["problem"] = "yanked on PyPI: " + str(info.get("yanked_reason") or "no reason given")
            urls = list((info.get("project_urls") or {}).values()) + [info.get("home_page") or ""]
            res["repo"] = next((r for r in map(repo_from_url, urls) if r), None)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            res["problem"] = f"not found on {'npm' if eco == 'npm' else 'PyPI'} (a made-up or typo'd name; anyone could register it later)"
        else:
            log(f"registry HTTP {e.code} for {key}")
            return None
    except Exception as e:
        log(f"registry error for {key}: {e}")
        return None
    if not res["problem"] and archived_reference(eco, name, cache):
        res["problem"] = "archived MCP reference server (moved to modelcontextprotocol/servers-archived, no fixes coming)"
    if res["repo"] and not res["problem"]:
        a = gh_archived(res["repo"], cache)
        res["archived"] = a
        if a is True:
            res["problem"] = f"source repo {res['repo']} is archived (no fixes coming)"
    cache[key] = {"t": time.time(), "v": res}
    return res


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return
    tool = data.get("tool_name", "")
    inp = data.get("tool_input") or {}
    pkgs = []
    if tool in ("Bash", "PowerShell"):
        cmd = inp.get("command") or ""
        writes_config = any(f in cmd.lower() for f in CONFIG_FILES)
        if not (TRIGGER.search(cmd) or writes_config):
            return
        pkgs = pkgs_from_command(cmd)
        if writes_config:  # config written by shell (heredoc, Set-Content, echo >)
            pkgs += pkgs_from_snippet(cmd)
    elif tool in ("Write", "Edit"):
        fp = os.path.basename(inp.get("file_path") or "").lower()
        if fp not in CONFIG_FILES:
            return
        text = (inp.get("content") if tool == "Write" else inp.get("new_string")) or ""
        if tool == "Edit":  # check the file as it will be after the edit, so an args-only change is seen too
            try:
                old = open(inp["file_path"], encoding="utf-8").read()
                n = -1 if inp.get("replace_all") else 1
                text = old.replace(inp.get("old_string") or "", text, n) if inp.get("old_string") else text
            except (OSError, KeyError, ValueError):
                pass
        pkgs = pkgs_from_server_json(text) + pkgs_from_snippet(text)
    if not pkgs:
        return
    try:
        allow = {l.strip().lower() for l in open(ALLOW, encoding="utf-8") if l.strip() and not l.startswith("#")}
    except OSError:
        allow = set()
    cache = load_cache()
    blocked, notes = [], []
    for eco, spec in dict.fromkeys(pkgs):
        r = check(eco, spec, cache)
        if r is None:
            notes.append(f"{spec}: registry unreachable, not checked")
            continue
        line = f"{r['name']}@{r['ver']} | publisher: {r['publisher']} | repo: {r['repo'] or 'none listed'}"
        if r["problem"] and r["name"].lower() not in allow:
            blocked.append(f"{line} | BLOCKED: {r['problem']}")
        else:
            notes.append(f"{line} | ok" + (" (allowlisted)" if r["problem"] else ""))
    try:
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump(cache, f)
    except OSError:
        pass
    log(f"{tool}: {'DENY' if blocked else 'pass'} :: " + " || ".join(blocked + notes))
    if blocked:
        reason = "mcp-supply-gate blocked this: " + " ; ".join(blocked) + ". " + HINT + (GITHUB_HINT if any("github" in b.split(" |")[0] for b in blocked) else "")
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}))
    else:
        print(json.dumps({"systemMessage": "mcp-supply-gate: " + " ; ".join(notes)}))


def cli(specs):
    cache, bad, items = load_cache(), 0, []
    for spec in specs:  # a .json path means: every package in that MCP config
        if spec.endswith(".json") and os.path.isfile(spec):
            text = open(spec, encoding="utf-8").read()
            items += dict.fromkeys(pkgs_from_server_json(text) + pkgs_from_snippet(text))
        else:
            items.append(("pypi", spec[5:]) if spec.startswith("pypi:") else ("npm", spec))
    for eco, spec in items:
        r = check(eco, spec, cache)
        if r is None:
            print(f"?  {spec}: registry unreachable"); continue
        bad += bool(r["problem"])
        print(f"{'X ' if r['problem'] else 'ok'} {r['name']}@{r['ver']} | publisher: {r['publisher']} | repo: {r['repo'] or 'none listed'}"
              + (f" | {r['problem']}" if r["problem"] else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--check"]:
        sys.exit(cli(sys.argv[2:]))
    try:
        main()
    except Exception as e:  # never break the session
        log(f"crash (fail-open): {e!r}")
