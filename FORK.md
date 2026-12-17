# freefall-claude: Freefall on your Claude plan

This is a personal fork of [Freefall](https://github.com/walidboulanouar/freefall) (MIT) that adds one
provider, `claude-plan:`, so Freefall can plan with your own Claude Pro, Max or Ultra plan instead of an
API key.

## How it works

`claude-plan:` runs the Claude Code CLI you installed and signed in to yourself, in headless mode
(`claude -p`, stream-json). Freefall never reads, copies or forwards your Claude login; Claude Code
handles it. Each planner turn starts one locked-down Claude Code process: no tools, no MCP servers, no
settings files, no slash commands, nothing saved to disk, an empty working folder, and no API keys in
its environment. The next process is started ahead of time to hide Claude Code's start-up time.

Code: `src/freefall/providers/claude_plan.py`, tests in `tests/test_claude_plan_provider.py`.

## Set up on your Mac

1. Install Claude Code and sign in with your Claude account: `claude auth login`.
2. Build Freefall from this repo: `make app`, then `open app/build/Freefall.app`.
3. In onboarding or Settings > Models, pick **Claude plan** (or click **Use Claude plan** on the
   Claude card). Model: `sonnet` by default; `haiku` is faster, `opus` is smarter.
4. Command line: `freefall run --dry-run --provider claude-plan:sonnet --text "scroll down"`.
5. `make doctor` shows a `Claude plan:` line saying whether Claude Code is found and signed in.

Settings (`~/.freefall/config.toml` or `~/Library/Application Support/Freefall/config.toml`):

- `claude_bin = "/absolute/path/to/claude"` if it is not in a usual install folder.
- `claude_effort = "low"` (default) | `medium` | `high` | `xhigh` | `max` | `""`.

## Things to know

- **Terms.** Anthropic's [legal and compliance page](https://code.claude.com/docs/en/legal-and-compliance)
  says third-party apps may not route requests through Claude plan credentials, but that it does not
  stop you signing in to the unmodified Claude Code with your own plan. This fork only ever runs your own
  unmodified Claude Code, for your own use on your own Mac. Whether that counts as "routing" is not
  spelled out, so there is some risk Anthropic sees it otherwise. Do not distribute it to other people.
- **Limits.** Every turn sends screenshots, so it uses your plan's limits faster than chatting.
- **Speed.** Expect it to be slower than an API key: each turn is a fresh Claude Code process.
- The Swift app changes are small (the provider list, the Claude card and the data disclosure) but
  were not compiled in the cloud session that wrote them; build with `make app` and report any error.
