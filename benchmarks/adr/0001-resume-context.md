# ADR-0001: Cost of the resume command and the context baseline (Track A)

Status: accepted. Date: 2026-12-01. Headless runs: Claude Code 2.1.333 and 2.1.334, model `claude-opus-5-5`.
The transcript scan covers earlier interactive sessions across several Claude Code versions and models.

Evidence labels used below:

- **author-reported**: a statement by the author with no published capture behind it.
- **author-measured, not reproducible from published data**: measured by the author with the harness in
  `benchmarks/harness/`, with private scripts over the author's transcripts, or with headless Claude Code
  sessions on the author's machine. The rows, transcripts
  and configuration behind it are private, so the number cannot be recomputed from this repository.

Units: occupation is the input side of a request (uncached + cache read + cache write), not billed tokens.
Characters are never called tokens. Every number here is a measurement of one private setup, not a
saving claim for this guide.

## Context

The author reported that Claude Code's `/context` showed about 10-11% of a 1M-token window in use right after
running the local resume command (author-reported). The measurement plan's gate G0 sent work to the command
itself only if the command added at least 3% of the window (30,000 tokens at 1M); below that, the occupation
is mostly the session baseline and the work moves there.

The transcript scan (`scan_transcripts.py`, author-measured, not reproducible from published data) decomposed
the symptom:

| Resume-command invocations | Value |
| --- | --- |
| Found / excluded / included | 247 / 18 / 229 |
| Median occupation before the command | 69,377 |
| Median occupation after the command | 91,663 |
| Median delta (p90) | 21,755 (34,009) |
| Median delta, first prompt of a session (n=198) | 22,614.5 |
| Median delta, mid-session (n=31) | 13,188 |

The median delta was about 2.2% of the window; the baseline before it was more than three times larger. On a
first prompt, part of the delta is not the command at all: MCP servers that finish connecting during the turn
add their tool lists to it. First-prompt turns with such late servers had a median delta of 24,263.5 (n=158),
against 13,357 without them (n=40); mid-session turns without them, 13,331 (n=29).

## Decision

a. **The resume command stays as it is, minus one read (arm A0g).** The author's local resume command no
   longer reads the vault-wide writing rules file. The commands that write to the vault (the author's local
   save and memorize commands) read it only if its full content is not visible in the current context, for
   example after a compaction. The `commands/` files in this repository are unchanged.
b. **The baseline is cut by project scope.** Each item is turned off where it is not used and kept where it
   is: claude.ai connectors with `disableClaudeAiConnectors` in a project's local settings
   ([reference](https://code.claude.com/docs/en/settings-reference#disableclaudeaiconnectors)); a personal MCP
   server moved from user scope to the [local scope](https://code.claude.com/docs/en/mcp#local-scope) of the
   projects that use it; skills with no recorded use set to `"off"` in
   [`skillOverrides`](https://code.claude.com/docs/en/settings-reference#skilloverrides); and the
   [skill listing budget](https://code.claude.com/docs/en/skills#skill-descriptions-are-cut-short) fixed in
   characters with `SLASH_COMMAND_TOOL_CHAR_BUDGET` in the `env` block of user settings. Documentation read on
   2026-12-01 for Claude Code 2.1.333.
c. **Arms A1, A1c, A2 and A3 are not adopted, and the paid layer is not opened.**

## Evidence

**Method.** A headless Claude Code session with two trivial user turns ("reply only: ok", no tools,
`--max-turns 1`, stream-json input) measures the input side of **request 2**. A run counts only if no MCP
server is still pending before request 2 (the `pendingMcpServers` field of the transcript's last tool-delta
attachment); a run with a pending server is discarded and repeated. Request 1 is not used: servers that connect
late are added on the next request, so request 1 undercounts. Runs start in an empty directory unless a project
directory is named. All rows below are author-measured, not reproducible from published data.

| Change | Before | After | Difference | Runs |
| --- | --- | --- | --- | --- |
| claude.ai connectors off in the most active project | 63,923 | 51,349 | -12,574 | project directory, 2.1.333 |
| One of two personal MCP servers moved from user scope to local scope | 52,170 | 49,587 | -2,583 | empty directory, 2.1.333; the "before" run is from earlier the same day, not immediately before |
| Unused skills off + listing budget 15,017 characters | 49,530 | 44,078 | -5,452 | empty directory, both 2.1.333; **failed acceptance** (one checked skill lost its description) |
| Unused skills off + listing budget 16,031 characters | 49,530 | 44,558 | -4,972 | empty directory, before 2.1.333, after 2.1.334; the version effect is **not isolated** |

The -4,972 row is not a clean before/after: Claude Code updated between the two runs. The rows were measured in
different directories and versions and are not added together.

**Cross-check of the connector group.** The same claude.ai connector group was measured twice: -12,574 inside
the most active project (above) and 12,561 in an empty directory with process-level toggles. The two agree;
they are two measurements of one group, not two savings. The same process-level runs weighed the two personal
MCP servers together at 4,811 and the Claude in Chrome integration at +2,291 when enabled (exploratory,
process-level, no persistent configuration).

**Skill listing** (characters of the listing entries, from the request body). Before: 125 entries, 28,971
characters. After turning off the 33 skills that could be turned off by settings (of 71 with no recorded use)
and fixing the budget at 16,031: 92 entries, 15,014 characters, with the three acceptance-check skills keeping
their descriptions. A budget of 15,017 failed that check. Because the listing has a fixed budget, the space
freed by turning skills off is refilled by other descriptions; the gain is reported for the change as a whole.

**Payload layer** (`run_payload.py`, characters, never tokens, median of 19 vaults in the current format):

| Arm | Median characters | Median per-vault reduction vs A0 (range) |
| --- | --- | --- |
| A0 (local resume command) | 34,161 | - |
| A0g (A0 without the vault-wide rules file) | 19,602 | 42.6% (17.3% to 64.5%) |
| A1 (sections with caps) | 7,799 | 76.8% |
| A1c (A1 with a 120-line cap) | 7,799 | 76.9% |
| A2 (state file) | 7,319 | 79.8% |

**Reproducibility.** Two empty-directory runs in the same state on 2.1.333, with an identical skill listing
(125 entries, 28,971 characters), measured 49,587 and 49,530 on request 2: a difference of 57.

**Final baseline:** 44,558 on request 2 (empty directory, 2.1.334). Usage basis for choosing what to turn off:
997 sessions since 2026-09-01.

**Excluded.** The headless measurements of 2026-11-30 used request 1, which undercounts late MCP servers.
They are not comparable with the rows above and are left out, together with every other request-1 number.
The cuts made that day (unused plugins off in user scope, the Workflow tool denied, the Artifact tool denied in
projects that never used it) are part of decision (b), but their effect on request 2 is **not measured**,
because they were applied before the request-2 method existed and no request-2 run without them was captured.

## Alternatives rejected

- **A1** (only the sections the summary uses, each capped): cuts characters of a payload that is already a
  small share of the window; the gain is estimated small, and adopting it would need the quality layer (probes
  of whether the resumed session still has what it needs), which was not run.
- **A1c** (A1 with the project memory file capped at 120 lines): an inert cap; only 1 of 19 vaults exceeds it,
  so its median payload matches A1's.
- **A2** (a short state file written by the save command): 79.8% against A1's 76.8% is no payload advantage
  that justifies a new artifact to maintain, nor the risk of a stale state file.
- **A3** (the command runs in a forked subagent and returns a capped summary): not measured, because the arm
  needs the paid layer (model-billed runs), which was not opened.

## Deviations

- Changes reached the author's working setup on exploratory evidence, before any pre-registration (hypotheses, arms and
  thresholds committed before measuring) was merged
  and without the quality layer.
- Gate G0 was written as a percentage of the window; at 1M, 3% is 30,000 tokens, so a command adding about
  2.2% passed as small. The threshold was not rewritten after the result.
- The payload layer ran before the fixtures it was meant to use; arms are specified in Python, not yet as arm
  files.
- Instrument validation against `/context` (the scan's numbers within 2% of `/context` for the same session):
  **not measured**, because no `/context` output was captured for a scanned session.
- The cap on headless sessions rose from 12 to 17 during the work; 15 were used.

## Limits

- One private configuration: the connectors, MCP servers, plugins and skills measured are the author's.
- Characters are not tokens. The payload layer counts characters only; the token counts above come from the
  API usage recorded in session transcripts (the scan) and in headless runs.
- Headless runs in an empty directory are not interactive use: no project files, no conversation, no
  project-level servers unless the run starts in that project.
- The weights of single connectors and servers were estimated from characters and are not published; only
  group measurements are.
- A0g defers reading the vault-wide rules file to the first write; it does not eliminate it. In a session
  that ends by saving, the final occupation does not change.
- "No recorded use" for skills means no invocation within the 90-day transcript retention that was in force.
- The order in which the skill listing drops descriptions under the budget is not explained by the usage
  counter Claude Code stores; the passing budget was found by measurement, not derived.

## Follow-up

- 2026-12-15: rerun the transcript scan and check that the three acceptance-check skills still keep their
  descriptions.
- After a Claude Code update, measure a new baseline with before and after on the same version.
- Rollback criterion: if an item turned off is missed, turn it back on in the scope where it was missed (a
  project's local settings or MCP local scope), not globally.
- Not measured, still open: instrument validation against `/context`; arm A0r (the English `commands/`
  layout, not yet covered by `run_payload.py`); token counts of the payload arms, which need the provider's
  token-counting endpoint and an API key that this work did not use.

## Candidates for the guide

Listed only; no guide section is written here.

- The skill listing has a fixed character budget: turning skills off refills it with other descriptions
  instead of freeing context, and the budget can be fixed in characters.
- MCP servers that connect late inflate the first prompt's occupation, which can be mistaken for the cost of
  the first command.
- Measure a headless baseline on request 2 with no server pending, not on request 1.
- claude.ai connectors can be turned off per project in settings instead of globally.
