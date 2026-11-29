# Captured CLI outputs (2026-11-30)

Real output from the installed CLIs, with ids and local paths blanked. Parsers are tested against these.

## claude (Claude Code 2.1.216)

argv: `claude -p --output-format json --json-schema <schema json> --tools "" --no-session-persistence --system-prompt <system> --strict-mcp-config --disable-slash-commands --model <model>`; prompt on stdin.

- Output: one JSON object on stdout. Fields seen: `is_error`, `result` (text), `usage.input_tokens`, `usage.output_tokens`, `total_cost_usd`, `terminal_reason`.
- `claude_auth_expired.json`: exit code 1, `is_error: true`, `result: "Failed to authenticate: OAuth session expired and could not be refreshed"`. The standalone CLI was not signed in when captured.
- **No successful capture exists yet.** Where the schema-constrained result sits in a successful response is NOT verified. The adapter reads `structured_output` if present, else parses `result`; confirm against a real success once the CLI is signed in.

## codex (codex-cli 0.172.0)

argv: `codex exec --json --output-schema <schema file> --sandbox read-only --ephemeral --skip-git-repo-check -C <temp dir> -o <last message file> -`; prompt on stdin.

- Output: JSONL events on stdout; the final message is written to the `-o` file.
- `codex_limit.jsonl`: exit code 1, stderr empty, `-o` file not written. Events `error` and `turn.failed` carry `You’ve hit your usage limit. … try again at 3:38 AM.` Note the curly apostrophe and the time with no date. An earlier run the same night printed `try again at Nov 30th, 2026 3:38 AM.`
- **No successful capture exists yet** (limit reached). Token usage fields on success are NOT verified; earlier tool logs showed a `turn.completed` event with a `usage` object holding `input_tokens`, `cached_input_tokens`, `output_tokens`, `reasoning_output_tokens`.

## agy (Antigravity CLI)

`-p` takes the prompt as its flag value, so a prompt cannot be piped with `-p`. Stdin delivery needs stream mode:

argv: `agy --input-format stream-json --output-format stream-json --json-schema <schema json> --print-timeout <N>s`; stdin: one line `{"event":"user","message":{"content":"<system>\n\n<prompt>"}}`, then EOF.

- There is no system-prompt flag; the system text is prepended to the prompt.
- Output: JSONL. `init`, several `step_update`, then `{"event":"result","result":{...}}`.
- `agy_ok.jsonl`: exit code 0. Result fields: `status` (`SUCCESS`), `structured_output` (the parsed object), `response` (text), `error` (on failure), `usage.input_tokens`, `usage.output_tokens`, `usage.thinking_tokens`.
- Fixed overhead observed: 12,561 input tokens (8,310 cached) for a 10-word prompt.
