"""A stand-in for the Claude Code CLI, for tests only. No model, no network.

Speaks the part of `claude -p` Freefall uses: stream-json in (one user
message on stdin) and stream-json out with partial messages. It refuses to
run unless Freefall's lockdown is on the command line.

Environment:
  CLAUDE_STUB_LOG    JSONL file: argv, environment keys and the message received
  CLAUDE_STUB_TEXT   the reply text (default: two command lines)
  CLAUDE_STUB_MODE   text (default) | tool | signed-out | limit | hang | crash | no-partials
"""

import json
import os
import sys
import time

MODE = os.environ.get("CLAUDE_STUB_MODE", "text")
LOG = os.environ.get("CLAUDE_STUB_LOG")
TEXT = os.environ.get("CLAUDE_STUB_TEXT", 'press cmd+t\ndone "opened a new tab"\n')
REQUIRED = [
    ["--tools", ""],
    ["--strict-mcp-config"],
    ["--setting-sources", ""],
    ["--no-session-persistence"],
    ["--disable-slash-commands"],
    ["--input-format", "stream-json"],
]


def out(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def has(argv, seq):
    return any(argv[i : i + len(seq)] == seq for i in range(len(argv)))


def main():
    argv = sys.argv[1:]
    for seq in REQUIRED:
        if not has(argv, seq):
            sys.stderr.write(f"stub: lockdown flag missing: {seq}\n")
            return 3
    line = sys.stdin.readline()
    msg = json.loads(line)
    if LOG:
        with open(LOG, "a") as f:
            f.write(json.dumps({"argv": argv, "env": sorted(os.environ), "msg": msg}) + "\n")
    out({"type": "system", "subtype": "init", "tools": [], "mcp_servers": []})
    if MODE == "crash":
        sys.stderr.write("stub: boom\n")
        return 1
    if MODE == "hang":
        time.sleep(60)
        return 0
    if MODE == "signed-out":
        out(
            {
                "type": "assistant",
                "message": {
                    "model": "<synthetic>",
                    "content": [{"type": "text", "text": "Not logged in · Please run /login"}],
                },
            }
        )
        out({"type": "result", "subtype": "success", "is_error": True, "result": "Not logged in · Please run /login"})
        return 1
    if MODE == "limit":
        out(
            {
                "type": "result",
                "subtype": "success",
                "is_error": True,
                "result": "Claude usage limit reached",
                "api_error_status": 429,
            }
        )
        return 1
    out({"type": "stream_event", "event": {"type": "message_start", "message": {"usage": {"input_tokens": 1234}}}})
    if MODE == "tool":
        out(
            {
                "type": "stream_event",
                "event": {
                    "type": "content_block_start",
                    "index": 0,
                    "content_block": {"type": "tool_use", "name": "Bash"},
                },
            }
        )
        time.sleep(5)
        return 0
    if MODE != "no-partials":
        out(
            {
                "type": "stream_event",
                "event": {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            }
        )
        for i in range(0, len(TEXT), 5):
            out(
                {
                    "type": "stream_event",
                    "event": {
                        "type": "content_block_delta",
                        "index": 0,
                        "delta": {"type": "text_delta", "text": TEXT[i : i + 5]},
                    },
                }
            )
        out(
            {
                "type": "stream_event",
                "event": {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn"},
                    "usage": {"output_tokens": 17},
                },
            }
        )
    out({"type": "assistant", "message": {"content": [{"type": "text", "text": TEXT}]}})
    out(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": TEXT,
            "usage": {"input_tokens": 1234, "output_tokens": 17},
        }
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
