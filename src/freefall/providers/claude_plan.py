"""Claude plan provider: plans through the user's own Claude Code CLI.

`claude-plan:` runs the Claude Code CLI the user installed and signed in with
(`claude auth login`, a Pro, Max, Ultra, Team or Enterprise plan) in headless
mode (`claude -p`, stream-json in and out). People with a Claude plan can then
run Freefall without an Anthropic API key. Personal use on your own computer
only: Anthropic does not let apps route other people's requests through a
Claude plan, so this provider never ships a sign-in of its own and never
touches the CLI's credentials.

What Freefall does and does not do here (same boundary as providers/chatgpt.py):

- It finds `claude` in the usual install folders, then absolute PATH folders
  (never empty, relative or current-folder entries), or takes an absolute
  `claude_bin` / FREEFALL_CLAUDE_BIN. The file and its folder must be owned by
  root or the user and not writable by others. It never installs, downloads
  or modifies Claude Code.
- It never reads, copies or forwards the user's Claude credentials. The CLI
  signs in by itself (Keychain on macOS). The child environment is trimmed
  and drops ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN and every other key, so
  requests are billed to the signed-in plan and not to a stray key.
- Claude Code runs locked down: no built-in tools (`--tools ""`), no MCP
  servers (`--strict-mcp-config` with an empty list), no user, project or
  local settings, no slash commands or skills, nothing saved to disk
  (`--no-session-persistence`), and an empty folder as working directory.
  If the model still asks for a tool, the step fails closed.
- The model writes Freefall command lines as plain text. They are yielded as
  they stream, so they go through the same LineParser, safety gate and mode
  (dry-run, background, drive) as every other provider.

Each `stream()` call is one fresh `claude -p` process with one turn: the brain
sends the whole prompt and the screenshots every turn. To hide the CLI's
start-up time, the next process is started ahead of time and waits on stdin;
the planner instructions therefore travel in the user message, and the
process's own system prompt is a fixed short preamble.
"""

from __future__ import annotations

import asyncio
import atexit
import json
import os
import tempfile
from pathlib import Path
from typing import Any, AsyncIterator, Sequence

from .base import Frame, Message, ProviderError, StreamTiming, ToolSpec
from .chatgpt import _SYSTEM_PATH, _candidate_dirs, _path_dirs, _safe_owner, ownership_issue, trusted_executable

SIGN_IN_HINT = "Run `claude auth login` in Terminal and sign in with your Claude account (Pro, Max or Ultra plan)."
INSTALL_HINT = (
    "Freefall could not find a trusted Claude Code CLI. Install it yourself (see code.claude.com/docs), "
    "run `claude auth login`, or set claude_bin / FREEFALL_CLAUDE_BIN to its absolute path."
)
EFFORTS = ("low", "medium", "high", "xhigh", "max")

SYSTEM_PREAMBLE = (
    "You are the planner inside Freefall, a voice and screen agent on the user's own Mac. "
    "You have no tools. The user message holds Freefall's instructions and the current screenshots. "
    "Answer only with Freefall command lines, one per line, in the grammar those instructions give. "
    "Freefall checks every line with its safety gate before anything happens."
)

# Environment the Claude Code CLI gets: what it needs to run, find its own
# sign-in (HOME, USER, the Keychain) and reach the network. Never an API key.
_ENV_KEEP = {
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "TMPDIR",
    "LANG",
    "TERM",
    "CLAUDE_CONFIG_DIR",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "NODE_EXTRA_CA_CERTS",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "NO_PROXY",
    "ALL_PROXY",
    "https_proxy",
    "http_proxy",
    "no_proxy",
    "all_proxy",
    "__CF_USER_TEXT_ENCODING",
}
# Set for the child: no update check or install in the middle of a turn.
_ENV_SET = {"DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_TERMINAL_TITLE": "1"}


def find_claude(config: Any = None, env: dict[str, str] | None = None, home: Path | None = None) -> str | None:
    """Absolute path to the user's Claude Code CLI, or None. Looks only; never installs."""
    if ownership_issue():
        return None
    env = os.environ if env is None else env
    explicit = (getattr(config, "claude_bin", "") or env.get("FREEFALL_CLAUDE_BIN") or "").strip()
    if explicit:
        p = os.path.expanduser(explicit)
        return trusted_executable(p) if os.path.isabs(p) else None
    home = home or Path.home()
    seen: set[str] = set()
    for folder in [str(home / ".claude/local"), *_candidate_dirs(home), *_path_dirs(env)]:
        if folder in seen or not _safe_owner(Path(folder)):
            continue
        seen.add(folder)
        found = trusted_executable(os.path.join(folder, "claude"))
        if found:
            return found
    return None


def child_env(claude: str, env: dict[str, str] | None = None, home: Path | None = None) -> dict[str, str]:
    """A trimmed environment for Claude Code. PATH holds only trusted folders:
    where `claude` was found, where it really lives (an npm install runs
    `#!/usr/bin/env node`), the usual install folders and the system ones."""
    env = os.environ if env is None else env
    out = {k: v for k, v in env.items() if k in _ENV_KEEP or k.startswith("LC_")}
    out.update(_ENV_SET)
    folders = [
        os.path.dirname(claude),
        os.path.dirname(os.path.realpath(claude)),
        *_candidate_dirs(home or Path.home()),
        *_SYSTEM_PATH,
    ]
    path: list[str] = []
    for f in folders:
        if f not in path and os.path.isdir(f) and _safe_owner(Path(f)):
            path.append(f)
    out["PATH"] = os.pathsep.join(path)
    return out


def launch_argv(claude: str, model: str = "", effort: str = "") -> list[str]:
    """The locked-down headless Claude Code command line."""
    argv = [
        claude,
        "-p",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--include-partial-messages",
        "--verbose",
        "--no-session-persistence",
        "--tools",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        '{"mcpServers":{}}',
        "--setting-sources",
        "",
        "--disable-slash-commands",
        "--permission-mode",
        "default",
        "--system-prompt",
        SYSTEM_PREAMBLE,
    ]
    if model:
        argv += ["--model", model]
    if effort:
        argv += ["--effort", effort]
    return argv


def build_turn(messages: Sequence[Message], images: Sequence[Frame]) -> dict:
    """One stream-json user message: screenshots first, then Freefall's
    instructions and the conversation as text. Images go inline (base64),
    never to disk."""
    system = "\n\n".join(m.content for m in messages if m.role == "system" and m.content)
    convo = [m for m in messages if m.role != "system" and m.content]
    if len(convo) == 1:
        text = convo[0].content
    else:
        text = "\n\n".join(f"[{m.role}]\n{m.content}" for m in convo)
    text = text or "Look at the screen and choose the next commands."
    if system:
        text = f"<freefall_instructions>\n{system}\n</freefall_instructions>\n\n{text}"
    content: list[dict] = []
    for f in images:
        if f.label:
            content.append({"type": "text", "text": f.label})
        content.append({"type": "image", "source": {"type": "base64", "media_type": f.mime, "data": f.b64()}})
    content.append({"type": "text", "text": text})
    return {"type": "user", "message": {"role": "user", "content": content}}


def _auth_problem(text: str) -> bool:
    t = text.lower()
    return any(
        w in t for w in ("not signed in", "not logged in", "/login", "authentication", "invalid api key", "oauth")
    )


def result_error(ev: dict) -> ProviderError:
    text = str(ev.get("result") or ev.get("subtype") or "unknown error")[:400]
    status = ev.get("api_error_status")
    status = status if isinstance(status, int) else None
    if _auth_problem(text):
        return ProviderError(f"Claude Code is not signed in ({text}). {SIGN_IN_HINT}", status=401)
    if "limit" in text.lower() and status is None:
        return ProviderError(f"Claude plan usage limit reached: {text}", status=429)
    return ProviderError(f"Claude Code error: {text}", status=status)


_LIVE: set[asyncio.subprocess.Process] = set()
_SPARE: dict[tuple, "_Proc"] = {}  # (argv, workdir) -> a started process waiting for its turn
_LOCKS: dict[tuple, asyncio.Lock] = {}


@atexit.register
def _kill_leftovers() -> None:
    """A process started ahead of time must not outlive the brain."""
    for proc in list(_LIVE):
        if proc.returncode is None:
            try:
                proc.kill()
            except (ProcessLookupError, OSError):
                pass
    _LIVE.clear()


class _Proc:
    """One `claude -p` process, started and waiting for its single turn."""

    def __init__(self, proc: asyncio.subprocess.Process):
        self.proc = proc
        _LIVE.add(proc)
        self.stderr: list[str] = []
        self._drain = asyncio.ensure_future(self._drain_stderr())

    async def _drain_stderr(self) -> None:
        assert self.proc.stderr is not None
        while True:
            line = await self.proc.stderr.readline()
            if not line:
                return
            self.stderr = (self.stderr + [line.decode("utf-8", "replace").rstrip()])[-20:]

    def alive(self) -> bool:
        return self.proc.returncode is None

    def stderr_tail(self) -> str:
        return " | ".join(s for s in self.stderr if s)[-400:]

    async def send(self, msg: dict) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write((json.dumps(msg) + "\n").encode())
        await self.proc.stdin.drain()
        self.proc.stdin.close()

    async def recv(self) -> dict | None:
        assert self.proc.stdout is not None
        while True:
            line = await self.proc.stdout.readline()
            if not line:
                return None
            try:
                msg = json.loads(line)
            except ValueError:
                continue  # not a protocol line
            if isinstance(msg, dict):
                return msg

    def kill(self) -> None:
        if self.proc.returncode is None:
            try:
                self.proc.kill()
            except ProcessLookupError:
                pass
        _LIVE.discard(self.proc)
        self._drain.cancel()
        try:  # reap it, so no zombie is left behind
            asyncio.ensure_future(self.proc.wait()).add_done_callback(lambda t: t.cancelled() or t.exception())
        except RuntimeError:
            pass  # the event loop is shutting down


class ClaudePlanProvider:
    """Plans with the user's Claude plan through their own Claude Code CLI."""

    supports_images = True
    supports_audio_in = False

    def __init__(
        self,
        model: str = "",
        *,
        claude_bin: str | None = None,
        workdir: str | None = None,
        effort: str = "low",
        argv: list[str] | None = None,
        env: dict[str, str] | None = None,
        turn_timeout_s: float = 90.0,
        prestart: bool = True,
    ):
        self.model = "" if model in ("", "default") else model
        self.name = f"claude-plan:{self.model or 'default'}"
        self.claude_bin = claude_bin
        self.workdir = workdir
        self.effort = effort if effort in EFFORTS else ""
        self._argv = argv
        self._env = env
        self.turn_timeout_s = turn_timeout_s
        self.prestart = prestart
        self.timing = StreamTiming()

    def _launch(self) -> list[str]:
        if self._argv is None:
            if not self.claude_bin:
                raise ProviderError(ownership_issue() or INSTALL_HINT)
            self._argv = launch_argv(self.claude_bin, self.model, self.effort)
        return self._argv

    async def _spawn(self) -> _Proc:
        argv = self._launch()
        cwd = self.workdir or tempfile.gettempdir()
        Path(cwd).mkdir(mode=0o700, parents=True, exist_ok=True)
        env = self._env if self._env is not None else child_env(argv[0])
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=cwd,
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=16 * 1024 * 1024,
            )
        except OSError as exc:
            raise ProviderError(f"could not start Claude Code: {exc.strerror or exc}") from exc
        return _Proc(proc)

    def _key(self) -> tuple:
        return (tuple(self._launch()), self.workdir or "")

    async def _take(self) -> _Proc:
        p = _SPARE.pop(self._key(), None)
        if p is not None and p.alive():
            return p
        if p is not None:
            p.kill()
        return await self._spawn()

    async def warm(self) -> None:
        """Start the next Claude Code process now (it waits on stdin; nothing
        about the screen is sent), so the next request skips its start-up.
        One spare per command line, shared by every provider instance (the
        brain makes a new provider for each task)."""
        key = self._key()
        lock = _LOCKS.setdefault(key, asyncio.Lock())
        async with lock:
            spare = _SPARE.get(key)
            if spare is None or not spare.alive():
                if spare is not None:
                    spare.kill()
                _SPARE[key] = await self._spawn()

    def _prestart_next(self) -> None:
        if not self.prestart:
            return

        async def go() -> None:
            try:
                await self.warm()
            except ProviderError:
                pass  # the next request reports it

        try:
            asyncio.ensure_future(go())
        except RuntimeError:
            pass  # the event loop is shutting down

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        self.timing = StreamTiming()
        p = await self._take()
        got_text = False
        try:
            await p.send(build_turn(messages, images))
            self.timing.mark_headers()
            loop = asyncio.get_running_loop()
            deadline = loop.time() + self.turn_timeout_s
            fallback: list[str] = []
            while True:
                if deadline - loop.time() <= 0:
                    raise TimeoutError
                async with asyncio.timeout_at(deadline):
                    ev = await p.recv()
                if ev is None:
                    tail = p.stderr_tail()
                    if _auth_problem(tail):
                        raise ProviderError(f"Claude Code is not signed in. {SIGN_IN_HINT}", status=401)
                    raise ProviderError("Claude Code stopped mid-turn" + (f": {tail}" if tail else ""))
                kind = ev.get("type")
                if kind == "stream_event":
                    inner = ev.get("event") or {}
                    itype = inner.get("type")
                    if itype == "content_block_start":
                        block = inner.get("content_block") or {}
                        if block.get("type") in ("tool_use", "server_tool_use"):
                            raise ProviderError(
                                "Claude asked for a tool, which Freefall does not allow; the step was stopped"
                            )
                    elif itype == "content_block_delta":
                        delta = inner.get("delta") or {}
                        if delta.get("type") == "text_delta" and delta.get("text"):
                            self.timing.mark_token()
                            got_text = True
                            yield str(delta["text"])
                    elif itype == "message_start":
                        usage = (inner.get("message") or {}).get("usage") or {}
                        self.timing.input_tokens = usage.get("input_tokens", self.timing.input_tokens)
                    elif itype == "message_delta":
                        usage = inner.get("usage") or {}
                        self.timing.output_tokens = usage.get("output_tokens", self.timing.output_tokens)
                        if (inner.get("delta") or {}).get("stop_reason") == "max_tokens":
                            self.timing.truncated = True
                elif kind == "assistant":
                    # Whole message: used only when no partial text arrived
                    # (an older CLI, or a synthetic error message).
                    for block in (ev.get("message") or {}).get("content") or []:
                        if block.get("type") in ("tool_use", "server_tool_use"):
                            raise ProviderError(
                                "Claude asked for a tool, which Freefall does not allow; the step was stopped"
                            )
                        if block.get("type") == "text":
                            fallback.append(str(block.get("text") or ""))
                elif kind == "result":
                    if ev.get("is_error"):
                        raise result_error(ev)
                    usage = ev.get("usage") or {}
                    self.timing.input_tokens = usage.get("input_tokens", self.timing.input_tokens)
                    self.timing.output_tokens = usage.get("output_tokens", self.timing.output_tokens)
                    if not got_text:
                        text = "".join(fallback).strip() or str(ev.get("result") or "").strip()
                        if text:
                            self.timing.mark_token()
                            yield text + "\n"
                    return
        except TimeoutError as exc:
            raise ProviderError(f"the Claude Code turn took longer than {self.turn_timeout_s:.0f} s") from exc
        finally:
            # One turn per process: stop it whatever happened (done, Esc
            # twice, a new utterance, an error), and get the next one ready.
            p.kill()
            self.timing.mark_done()
            self._prestart_next()


async def close_all() -> None:
    """Stop every spare process (brain shutdown, tests)."""
    for p in list(_SPARE.values()):
        p.kill()
    _SPARE.clear()
    _LOCKS.clear()


def create(model: str, config: Any) -> ClaudePlanProvider:
    data_dir = Path(getattr(config, "data_dir", "") or Path.home() / ".freefall").expanduser()
    return ClaudePlanProvider(
        model,
        claude_bin=find_claude(config),
        workdir=str(data_dir / "claude-plan-workdir"),
        effort=getattr(config, "claude_effort", "low"),
    )
