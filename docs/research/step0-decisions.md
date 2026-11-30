# Step 0 — decisions made on your behalf

Every point where I departed from the plan, chose between readings, or declined a review finding. Each line says what I decided, why, and what it costs if I was wrong. You can overrule any of them.

## While building

| # | Task | Decision | Why | Cost if wrong |
|---|---|---|---|---|
| 1 | 1 | The CLI loads a fixed list of command modules; each registers itself | The plan did not say how commands get loaded | One list changes |
| 2 | 1 | `register()` takes an optional fourth argument to add flags | Commands needed their own flags | None; older calls still work |
| 3 | 2 | Smoke tests share one real run instead of one run per test | The embedding model takes seconds to load | Slower tests only |
| 4 | 2 | Added a `numpy_knn_ok` field; the model cache lives in `~/.cache/tnl/fastembed` | A temp-folder cache would download again after cleanup | One path constant |
| 5 | 3 | Claude and Codex success paths were first tested against envelopes built from observed field names | Both CLIs were unusable at the time | Closed: real success captures now exist for both |
| 6 | 3 | Antigravity is driven in stream-json mode | `agy -p` only takes the prompt as a flag value, which breaks the stdin-only rule | None |
| 7 | 3 | Limit wording is checked only on failed calls | A correct answer about "rate limit" papers would otherwise be thrown away | Closed after review: also checked when a call ends with no usable result |
| 8 | 3 | The three CLI adapters share one test file | Shared builders | None |
| 9 | 3 | Claude is called with `--strict-mcp-config` and `--disable-slash-commands` | Keeps your MCP servers and skills out of a pure JSON call | Two flags removed |
| 10 | 5 | Probe targets gained `json_body`, `items_field`, `min_items`; results gained `unexpected_status`, `empty`, `too_few` | The first real run called bioRxiv and EUR-Lex "ok" on an error message and an empty answer | Extra fields are optional |
| 11 | 5 | `probe()` takes an optional per-host throttle | Tests never sleep; the CLI always passes one | None |
| 12 | 4 | E0 rows carry calls, error text and verdicts; a backend is not called again after a limit or unavailable error | Needed to compare verdicts and to never retry into a limit | Additive |
| 13 | 4 | Built a screening benchmark beyond the plan's E0 | You asked for a researched shortlist, LFM3-1.7B, and single against hybrid at equal compute | Pulls part of step 2's E2/E3 forward |
| 14 | 4 | Batch 10 recommended although the plan's rule is met by batch 30 | 30 gave no reliable speed gain; Gemma's three extra misses there were known papers | Screening somewhat slower than it could be |
| 15 | 4 | The strict-prompt arm of E3 was not run | The harness has one prompt; your request was model and hybrid comparison | A stricter prompt that cuts volume goes unfound until step 2 |
| 16 | 4 | No Claude calls scheduled; starting caps Codex 50 items a day, Claude 0 | The CLI ran Fable when Sonnet was requested and reports a cost per call | The deep pass waits longer than needed |
| 17 | 7 | Brush strokes are revealed bristle by bristle on a scroll timeline, not by an SVG mask | A mask gives one straight leading edge | About an evening to swap |
| 18 | 7 | Smoothness was not recorded | The browser pane was in the background and drew about one frame a second | A stuttering cover goes unnoticed until you look |

One process note: the benchmark's first tests were written after its code, not before. The reviewer checked them and judged that all 21 can fail under a plausible bug.

## After the independent review

Reviewer: Codex (gpt-6.2-sol, high effort), read-only, whole branch. Verdict: not ready without fixes. It found 5 critical and 12 important issues. Nineteen fixes went in, each with a test that failed first; the suite went from 119 to 157 tests.

Findings I did **not** fix:

| # | Finding | Decision | Why | Cost if wrong |
|---|---|---|---|---|
| 19 | On Linux, a timed-out CLI's child processes may survive | Left | It cannot be exercised on this Windows PC; Windows already kills the whole tree | On Linux a hung CLI could keep using quota |
| 20 | `.cmd` shims go through `cmd /c`, which can mangle special characters in arguments | Left | Only Codex is a shim here, and its command line holds flags and temp paths | A shim-installed CLI given JSON with `& | % ^` on its command line could misread it |
| 21 | Claude's JSON schema is still on the command line | Left | The CLI has no schema-file flag; `claude` is a native program with a 32,000-character limit | A schema for roughly 80 or more ids would not start |
| 22 | The probe's byte cap does not cover redirect bodies or compressed streams (reviewer: critical) | Re-graded minor, left | The probe is a one-off tool against 32 known addresses. The requirement moves to step 1's shared fetcher | A hostile address could make the probe read more than its cap |
| 23 | Variables of the surrounding Claude session still reach CLI children | Left | Some may carry the sign-in; removing them is untested | The model flag may stay ignored when a call starts inside a Claude session |

Points the reviewer declined to judge, and my call on each:

| # | Point | My call |
|---|---|---|
| 24 | Live sign-in, billing, reachability | Codex and Antigravity re-run for real after the fixes: both work. Claude billing and model stay open for you |
| 25 | Model rankings, labels, GPU timings | They stand as reported, with the limits listed in the benchmark report |
| 26 | Visual quality | Yours to judge |
| 27 | SQLite upgrade and the discovery gate | First task of step 1, and the gate of step 2 |

## Small findings left for later

- `--batch 0` and negative batch sizes are not rejected up front in `bench-screen`.
- The default benchmark and E0 input files are not included if the package is installed as a wheel.
- E0 checks returned ids over the whole run, not per batch, and drops unknown token counts from its sums.
- Benchmark run files do not record which dataset they were scored against.
- The Ollama timeout applies per read, not to the whole request; two helper calls in the benchmark send the default User-Agent.
- A deeply nested JSON body could abort a probe report.
- Two subprocess tests are weaker than their names: one cannot detect a mangled argument, one does not prove child processes die.

## Not re-run after the fixes

The Claude adapter now puts the system prompt in a file and runs in an empty temporary folder. Only the flag's existence was checked. No real Claude call was made, because none is allowed until the billing question is answered.
