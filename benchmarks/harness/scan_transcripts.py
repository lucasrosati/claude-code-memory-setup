#!/usr/bin/env python3
"""Phase 0.2: context occupation around past resume-command invocations.

Zero LLM, stdlib only. Reads Claude Code transcripts (~/.claude/projects/<project>/*.jsonl),
finds each turn opened by the resume command and reports, per invocation:

  before = input side (uncached + cache read + cache write) of the first main-chain request
           of that turn: session baseline + anything earlier + the expanded command body
  after  = input side + output of the last main-chain request of that turn
  delta  = after - before: what the command made the agent read and write

Occupation, not billed tokens (see benchmarks/README.md). Subagent (sidechain) requests are
excluded. Turns with a compaction, or without usage, are kept in the rows but excluded from
the aggregates. delta excludes the expanded command body (it is in `before`) and, on a first
prompt, may include tool lists of MCP servers that connect late. Rows and --by-project contain
project paths: keep them local; the default aggregate output carries no project names.

  python3 benchmarks/harness/scan_transcripts.py --out rows.jsonl > aggregates.json
  python3 benchmarks/harness/scan_transcripts.py --self-test
"""
import argparse
import json
import os
import re
import statistics
import sys
import tempfile

DEFAULT_COMMANDS = ("retomar", "resume")
# Closing lines of commands/resume.md and the author's local PT version, plus the ack line a
# context supervisor in the author's setup appends after the summary.
END_MARKERS = ("Context loaded.", "Contexto carregado.", "OCS-ACK ")


def _is_real_prompt(d):
    """A prompt typed by the user (or a slash command), not a tool result or injected meta text."""
    if d.get("type") != "user" or d.get("isMeta") or d.get("isSidechain"):
        return False
    c = (d.get("message") or {}).get("content")
    if isinstance(c, str):
        return True
    return isinstance(c, list) and not any(x.get("type") == "tool_result" for x in c)


def _prompt_text(d):
    c = d["message"]["content"]
    return c if isinstance(c, str) else " ".join(x.get("text", "") for x in c)


def scan_file(path, cmd_re):
    entries = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                entries.append(json.loads(line))
            except ValueError:
                continue  # truncated last line of a live session
    # Usage snapshots repeat per content block; keep the last one per request id.
    usage = {}
    for d in entries:
        m = d.get("message")
        # "<synthetic>" messages are written by the client (errors, interrupts) with zeroed usage.
        if (d.get("type") == "assistant" and not d.get("isSidechain") and isinstance(m, dict)
                and m.get("usage") and m.get("model") != "<synthetic>"):
            usage[d.get("requestId") or d.get("uuid")] = (m["usage"], m.get("model"), d.get("version"))

    rows, prompts = [], [i for i, d in enumerate(entries) if _is_real_prompt(d)]
    for n, start in enumerate(prompts):
        text = _prompt_text(entries[start])
        if not cmd_re.search(text):
            continue
        end = prompts[n + 1] if n + 1 < len(prompts) else len(entries)
        turn = entries[start:end]
        req_ids, end_marker = [], False
        for j, d in enumerate(turn):
            if d.get("type") == "assistant" and not d.get("isSidechain"):
                rid = d.get("requestId") or d.get("uuid")
                if rid in usage and rid not in req_ids:
                    req_ids.append(rid)
                c = d["message"].get("content")
                if rid in usage and isinstance(c, list) and any(
                        x.get("type") == "text" and any(k in x.get("text", "") for k in END_MARKERS) for x in c):
                    end_marker = True  # the command's closing line: later requests in the turn are task work
                    turn = turn[:j + 1]
                    break
        compacted = any(d.get("subtype") == "compact_boundary" for d in turn)
        row = {"file": path, "project": os.path.basename(os.path.dirname(path)),
               "timestamp": entries[start].get("timestamp"), "first_prompt": n == 0,
               "args": (cmd_re.search(text).group("args") or "").strip(), "requests": len(req_ids),
               "end_marker": end_marker,
               "compacted": compacted, "before": None, "after": None, "delta": None,
               "model": None, "version": None, "status": "ok"}
        if not req_ids:
            row["status"] = "no_usage"
        else:
            first, last = usage[req_ids[0]], usage[req_ids[-1]]
            keys = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
            if any(first[0].get(k) is None for k in keys) or any(last[0].get(k) is None for k in keys + ("output_tokens",)):
                row["status"] = "missing_fields"  # missing is not zero
            else:
                row["before"] = sum(first[0][k] for k in keys)
                row["after"] = sum(last[0][k] for k in keys) + last[0]["output_tokens"]
                row["delta"] = row["after"] - row["before"]
            row["model"], row["version"] = last[1], last[2]
            if compacted:
                row["status"] = "compacted"
            elif row["status"] == "ok" and not end_marker:
                row["status"] = "no_end_marker"  # interrupted, stopped early, or the turn may include task work
        rows.append(row)
    return rows


def _stats(values):
    v = sorted(values)
    if not v:
        return None
    p90 = v[max(0, -(-9 * len(v) // 10) - 1)]  # nearest rank
    return {"n": len(v), "median": statistics.median(v), "p90": p90, "min": v[0], "max": v[-1]}


def aggregate(rows, by_project=False):
    out = {"invocations": len(rows), "excluded": {}, "groups": {}}
    for r in rows:
        if r["status"] != "ok":
            out["excluded"][r["status"]] = out["excluded"].get(r["status"], 0) + 1
    ok = [r for r in rows if r["status"] == "ok"]
    groups = {"ALL": ok,
              "first_prompt": [r for r in ok if r["first_prompt"]],
              "mid_session": [r for r in ok if not r["first_prompt"]],
              "no_args": [r for r in ok if not r["args"]],
              "with_args": [r for r in ok if r["args"]]}
    if by_project:  # project directory names are private: never publish this view
        for r in ok:
            groups.setdefault("project:" + r["project"], []).append(r)
    for name, rs in groups.items():
        out["groups"][name] = {
            "delta": _stats([r["delta"] for r in rs]),
            "before": _stats([r["before"] for r in rs]),
            "after": _stats([r["after"] for r in rs]),
            "before_first_prompt": _stats([r["before"] for r in rs if r["first_prompt"]]),
            "models": sorted({r["model"] for r in rs if r["model"]}),
            "versions": sorted({r["version"] for r in rs if r["version"]}),
        }
    return out


def scan(root, commands):
    names = "|".join(re.escape(c) for c in commands)
    cmd_re = re.compile(r"<command-name>/(?:%s)</command-name>(?:\s*<command-args>(?P<args>[^<]*)</command-args>)?" % names)
    rows = []
    for proj in sorted(os.listdir(root)):
        pdir = os.path.join(root, proj)
        if not os.path.isdir(pdir):
            continue
        for f in sorted(os.listdir(pdir)):  # top level only: subagent transcripts live in subdirs
            if f.endswith(".jsonl"):
                rows.extend(scan_file(os.path.join(pdir, f), cmd_re))
    return rows


def _self_test():
    def a(rid, inp, cr, cw, out, side=False, text=None, model="m"):
        content = [{"type": "text", "text": text}] if text else [{"type": "tool_use"}]
        return {"type": "assistant", "requestId": rid, "isSidechain": side, "version": "9.9",
                "message": {"model": model, "content": content,
                            "usage": {"input_tokens": inp, "cache_read_input_tokens": cr,
                                      "cache_creation_input_tokens": cw, "output_tokens": out}}}
    cmd = {"type": "user", "message": {"content": "<command-name>/retomar</command-name>\n<command-args>5 auth</command-args>"}}
    lines = [
        cmd,
        {"type": "user", "isMeta": True, "message": {"content": [{"type": "text", "text": "# body"}]}},
        a("r1", 2, 70000, 8000, 300), a("r1", 2, 70000, 8000, 300),
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}},
        a("s1", 1, 1, 1, 999999, side=True),
        a("r2", 2, 78000, 20000, 1000, text="Contexto carregado. No que trabalhamos hoje?"),
        a("r2b", 2, 99000, 9000, 10),  # turn that keeps working after the summary
        {"type": "user", "message": {"content": "next prompt"}},
        a("r3", 2, 99000, 500, 50),
        {"type": "user", "message": {"content": "<command-name>/retomarsegurancamedapp</command-name>"}},
        a("r4", 2, 1, 1, 1),
        {"type": "user", "message": {"content": "<command-name>/resume</command-name>"}},
        {"type": "system", "subtype": "compact_boundary"},
        a("r5", 2, 1, 1, 1, text="Context loaded."),
        {"type": "user", "message": {"content": "<command-name>/retomar</command-name>"}},
        a("r6", 2, 50000, 0, 10), a("r7", 0, 0, 0, 0, text="API Error", model="<synthetic>"),
        {"type": "user", "message": {"content": "<command-name>/retomar</command-name>"}},
    ]
    with tempfile.TemporaryDirectory() as root:
        os.mkdir(os.path.join(root, "proj"))
        with open(os.path.join(root, "proj", "s.jsonl"), "w") as fh:
            fh.write("\n".join(json.dumps(x) for x in lines) + "\n{truncated")
        rows = scan(root, DEFAULT_COMMANDS)
    assert [r["status"] for r in rows] == ["ok", "compacted", "no_end_marker", "no_usage"], rows
    r = rows[0]
    assert (r["before"], r["after"], r["delta"], r["requests"]) == (78002, 99002, 21000, 2), r
    assert r["first_prompt"] and r["args"] == "5 auth" and not rows[1]["first_prompt"]
    assert rows[2]["after"] == 50012, rows[2]  # synthetic zero usage ignored
    agg = aggregate(rows)
    assert agg["excluded"] == {"compacted": 1, "no_end_marker": 1, "no_usage": 1}
    assert agg["groups"]["ALL"]["delta"] == {"n": 1, "median": 21000, "p90": 21000, "min": 21000, "max": 21000}
    assert agg["groups"]["mid_session"]["delta"] is None and not any(k.startswith("project:") for k in agg["groups"])
    assert "project:proj" in aggregate(rows, by_project=True)["groups"]
    assert _stats([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])["p90"] == 9
    print("self-test ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=os.path.expanduser("~/.claude/projects"))
    ap.add_argument("--command", action="append", help="command name without slash (repeatable; default: retomar, resume)")
    ap.add_argument("--out", help="write per-invocation rows (JSONL, private) to this path")
    ap.add_argument("--by-project", action="store_true", help="add per-project groups (private: names leak)")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return _self_test()
    rows = scan(args.root, args.command or DEFAULT_COMMANDS)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    json.dump(aggregate(rows, args.by_project), sys.stdout, indent=2, ensure_ascii=False)
    print()


if __name__ == "__main__":
    sys.exit(main())
