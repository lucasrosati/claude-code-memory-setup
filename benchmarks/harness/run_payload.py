#!/usr/bin/env python3
"""Track A, layer A-L1: payload of the resume command per arm. Zero LLM, stdlib only.

Builds the exact text each arm hands to the agent for a project vault and reports characters,
UTF-8 bytes and lines (never called tokens: token counts need the provider's counting endpoint).

  A0  local /retomar, upper bound: every file and command output it tells the agent to read
      (vault detection, log listing, $VAULT_DIR/CLAUDE.md, _moc.md, the project CLAUDE.md,
      the last 3 rich logs in full, frontmatter + Stats of newer auto-logs, the last 3 decision
      entries, chat-memory.md). Task-tracker lookups (MCP) are not files and are left out of every arm.
  A0g A0 without reading $VAULT_DIR/CLAUDE.md (vault writing rules, used by /salvar).
  A1  sections: the project CLAUDE.md, plus only what the summary uses, each capped by head.
  A1c A1 with the project CLAUDE.md capped at 120 lines.
  A2  state: a <=50-line _state.md (simulated from the latest logs, as /salvar would write it)
      plus the project's "## Fatos permanentes" section.

Section and file names follow the author's local Portuguese commands (/retomar, /salvar,
projeto/decisoes.md, "Estado para retomada"); the English layout of commands/ (arm A0r) is measured
separately with --a0r on its public fixture.

shortcut: A1/A2 are specified here in Python; the arm files in benchmarks/arms/resume/ must
reproduce these bytes before the session layer (CI check in the plan).

  python3 benchmarks/harness/run_payload.py --all > payload.json      # every vault with logs
  python3 benchmarks/harness/run_payload.py "$VAULT_DIR/<project>"     # one vault
  python3 benchmarks/harness/run_payload.py --self-test
"""
import argparse
import json
import os
import re
import statistics
import sys
import tempfile

ROOT = os.environ.get("VAULT_DIR", os.path.expanduser("~/ObsidianVault"))
N_RICH, N_DECISIONS, STATE_MAX_LINES, A1C_PROJECT_LINES = 3, 3, 50, 120


def read(p):
    if not os.path.isfile(p):
        return ""
    with open(p, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def is_auto(text):
    return "  - auto-log" in text.splitlines()


def sections(text):
    """Level-2 sections: {heading: body}, in order."""
    out, cur = {}, None
    for line in text.splitlines():
        if line.startswith("## "):
            cur = line[3:].strip()
            out[cur] = []
        elif cur is not None:
            out[cur].append(line)
    return {k: "\n".join(v).strip("\n") for k, v in out.items()}


def frontmatter(text):
    m = re.match(r"---\n.*?\n---\n", text, re.S)
    return m.group(0) if m else ""


def title(text):
    m = re.search(r'(?m)^title:\s*"?(.*?)"?\s*$', frontmatter(text))
    return m.group(1) if m else ""


def head(text, n):
    return "\n".join(text.splitlines()[:n])


def find_section(secs, *prefixes):
    for k, v in secs.items():
        if any(k.lower().startswith(p) for p in prefixes):
            return v
    return ""


def open_items(text):
    """'- [ ]' lines with their indented continuation lines."""
    out, keep = [], False
    for line in text.splitlines():
        if re.match(r"\s*- \[ \]", line):
            keep = True
            out.append(line)
        elif keep and line.startswith(("  ", "\t")) and line.strip():
            out.append(line)
        else:
            keep = False
    return out


def last_decisions(text, n):
    parts = re.split(r"(?m)^(?=## )", text)
    return [p.strip("\n") for p in parts if p.startswith("## ")][-n:]


def load(vault):
    logs_dir = os.path.join(vault, "logs")
    names = sorted(os.listdir(logs_dir), key=lambda f: os.path.getmtime(os.path.join(logs_dir, f)), reverse=True) \
        if os.path.isdir(logs_dir) else []
    logs = [(f, read(os.path.join(logs_dir, f))) for f in names if f.endswith(".md")]
    rich = [(f, t) for f, t in logs if not is_auto(t)]
    newer_auto = []
    for f, t in logs:  # auto-logs newer than the latest rich one
        if not is_auto(t):
            break
        newer_auto.append((f, t))
    return {
        "name": os.path.basename(vault.rstrip("/")),
        "vault": vault,
        "listing": "\n".join(("auto " if is_auto(t) else "rico ") + f for f, t in logs[:20]),
        "general": read(os.path.join(os.path.dirname(vault.rstrip("/")), "CLAUDE.md")),
        "moc": read(os.path.join(vault, "_moc.md")),
        "project": read(os.path.join(vault, "CLAUDE.md")),
        "rich": rich[:N_RICH],
        "newer_auto": newer_auto,
        "decisions": last_decisions(read(os.path.join(vault, "projeto", "decisoes.md")), N_DECISIONS),
        "chat": read(os.path.join(vault, "chat-memory.md")),
    }


def arm_a0(v, general=True):
    parts = [f"projeto={v['name']} vault={v['vault']}", v["listing"], v["general"] if general else "", v["moc"], v["project"]]
    parts += [t for _, t in v["rich"]]
    parts += [frontmatter(t) + "## Stats\n" + sections(t).get("Stats", "") for _, t in v["newer_auto"]]
    parts += v["decisions"] + [v["chat"]]
    return "\n".join(p for p in parts if p)


def _summary_bits(v, cap_pending):
    out = []
    if v["rich"]:
        f, t = v["rich"][0]
        s = sections(t)
        out.append(f"# Última sessão: {f[:10]} — {title(t)}")
        out.append(head(find_section(s, "o que foi feito"), 15))
        out.append("## Estado para retomada\n" + head(find_section(s, "estado para retomada"), 25))
    pend = [line for _, t in v["rich"] for line in open_items(t)]
    if pend:
        out.append("## Pendências abertas\n" + "\n".join(pend[:cap_pending]))
    if v["decisions"]:
        decs = []
        for d in v["decisions"]:
            first = next((ln for ln in d.splitlines() if ln.startswith("- **Decisão")), "")
            decs.append(d.splitlines()[0] + ("\n" + first if first else ""))
        out.append("## Decisões recentes\n" + "\n".join(decs))
    return out


def arm_a1(v, project_lines=None):
    # keepends: under the cap the file is byte-identical to A1
    project = "".join(v["project"].splitlines(keepends=True)[:project_lines]) if project_lines else v["project"]
    out = [project] + _summary_bits(v, 30)
    if v["newer_auto"]:
        out.append(f"depois disso: {len(v['newer_auto'])} sessões curtas, sem log rico")
    chat = v["chat"][len(frontmatter(v["chat"])):]
    if chat.strip():
        out.append(chat.strip())
    return "\n".join(p for p in out if p)


def arm_a2(v):
    state = head("\n".join(p for p in _summary_bits(v, 20) if p), STATE_MAX_LINES)
    facts = sections(v["project"]).get("Fatos permanentes", "")
    return "\n".join(p for p in (state, "## Fatos permanentes\n" + facts if facts else "") if p)


def arm_a1c(v):
    return arm_a1(v, A1C_PROJECT_LINES)


def arm_a0g(v):
    """A0 without reading $VAULT_DIR/CLAUDE.md (vault writing rules, used by /salvar)."""
    return arm_a0(v, general=False)


ARMS = {"A0": arm_a0, "A0g": arm_a0g, "A1": arm_a1, "A1c": arm_a1c, "A2": arm_a2}
REDUCED = ("A0g", "A1", "A1c", "A2")


def current_format(v):
    """Latest rich log has the sections A1/A2 extract; older formats would read as savings."""
    s = sections(v["rich"][0][1]) if v["rich"] else {}
    return bool(find_section(s, "o que foi feito") and find_section(s, "estado para retomada"))


def measure(vault):
    v = load(vault)
    row = {"vault": v["name"], "rich_logs_used": len(v["rich"]), "current_format": current_format(v),
           "project_claude_md_lines": v["project"].count("\n") + 1 if v["project"] else 0}
    for name, fn in ARMS.items():
        text = fn(v)
        row[name] = {"chars": len(text), "bytes": len(text.encode("utf-8")), "lines": text.count("\n") + 1}
    for name in REDUCED:
        a0 = row["A0"]["chars"]
        row[name]["reduction_vs_A0_pct"] = round(100 * (1 - row[name]["chars"] / a0), 1) if a0 else None
    return row


def _self_test():
    with tempfile.TemporaryDirectory() as root:
        vault = os.path.join(root, "proj")
        os.makedirs(os.path.join(vault, "logs"))
        os.makedirs(os.path.join(vault, "projeto"))
        with open(os.path.join(root, "CLAUDE.md"), "w") as fh:
            fh.write("regras gerais\n" * 50)
        with open(os.path.join(vault, "CLAUDE.md"), "w") as fh:
            fh.write("# P\n## Regras\nr\n## Fatos permanentes\n- fato 1\n" + "- fato extra\n" * 200)
        with open(os.path.join(vault, "projeto", "decisoes.md"), "w") as fh:
            fh.write("".join(f"## 2026-0{i} — d{i}\n- **Decisão:** x{i}\n- detalhe\n" for i in range(1, 6)))
        for i, auto in ((1, False), (2, False), (3, False), (4, False), (5, True)):
            body = ("---\ntitle: \"L%d\"\ntags:\n  - auto-log\n---\n## Stats\n- s\n" % i) if auto else (
                "---\ntitle: \"L%d\"\n---\n## O que foi feito\n%s## Pendências\n- [ ] p%d\n  - sub\n- [x] feito\n"
                "## Estado para retomada\n- próxima %d\n" % (i, "- item\n" * 40, i, i))
            p = os.path.join(vault, "logs", f"2026-11-0{i}-l{i}.md")
            with open(p, "w") as fh:
                fh.write(body)
            os.utime(p, (i * 1000, i * 1000))
        v = load(vault)
        assert [f[:10] for f, _ in v["rich"]] == ["2026-11-04", "2026-11-03", "2026-11-02"], v["rich"]
        assert len(v["newer_auto"]) == 1 and len(v["decisions"]) == 3 and v["decisions"][0].startswith("## 2026-03")
        a0, a1, a2 = arm_a0(v), arm_a1(v), arm_a2(v)
        assert "regras gerais" in a0 and "regras gerais" not in a1 and "regras gerais" not in a2
        assert "- [ ] p4\n  - sub\n- [ ] p3" in a1 and "- [x] feito" not in a1 and "p1" not in a1
        assert "- **Decisão:** x5" in a1 and "- detalhe" not in a1 and "depois disso: 1" in a1
        assert "- fato 1" in a2 and "## Regras" not in a2
        assert len(a2.split("## Fatos permanentes")[0].splitlines()) <= STATE_MAX_LINES
        a1c, cap = arm_a1c(v), "".join(v["project"].splitlines(keepends=True)[:A1C_PROJECT_LINES])
        assert cap.count("\n") == A1C_PROJECT_LINES and a1c.startswith(cap)
        assert a1c[len(cap):] == a1[len(v["project"]):]  # only the cap differs
        short = dict(v, project="# P\n- f\n")
        assert arm_a1c(short) == arm_a1(short)  # under the cap: byte-identical
        assert len(a0) > len(a1) > len(a1c) and current_format(v)
        a0g = arm_a0g(v)
        assert "regras gerais" not in a0g and a0g == a0.replace(v["general"] + "\n", "", 1)  # only the general file differs
        r = measure(vault)
        assert r["A1"]["reduction_vs_A0_pct"] > 0 and r["A0"]["bytes"] >= r["A0"]["chars"]
        assert r["A1c"]["reduction_vs_A0_pct"] > r["A1"]["reduction_vs_A0_pct"]
    print("self-test ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("vaults", nargs="*")
    ap.add_argument("--all", action="store_true", help=f"every vault under {ROOT} with at least {N_RICH} rich logs")
    ap.add_argument("--current-format", action="store_true",
                    help="keep only vaults whose latest rich log has the sections A1/A2 extract")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--a0r", action="store_true", help="measure the synthetic default English /resume")
    args = ap.parse_args()
    if args.a0r:
        if args.vaults or args.all or args.current_format or args.self_test:
            ap.error("--a0r runs independently on its bundled fixture")
        from resume_en import fixture_payload

        payload = fixture_payload()
        print(json.dumps({"A0r": {"chars": len(payload), "bytes": len(payload.encode("utf-8")),
                                  "lines": len(payload.splitlines())}}, indent=2))
        return
    if args.self_test:
        return _self_test()
    vaults = list(args.vaults)
    if args.all:
        vaults += [os.path.join(ROOT, d) for d in sorted(os.listdir(ROOT)) if os.path.isdir(os.path.join(ROOT, d, "logs"))]
    rows = [r for r in map(measure, vaults) if (args.vaults or r["rich_logs_used"] >= N_RICH)
            and (r["current_format"] or not args.current_format)]
    summary = {arm: {"median_reduction_vs_A0_pct": statistics.median(r[arm]["reduction_vs_A0_pct"] for r in rows),
                     "min": min(r[arm]["reduction_vs_A0_pct"] for r in rows),
                     "max": max(r[arm]["reduction_vs_A0_pct"] for r in rows)} for arm in REDUCED} if rows else {}
    json.dump({"unit": "characters (not tokens)", "vaults": len(rows), "summary": summary, "rows": rows},
              sys.stdout, indent=2, ensure_ascii=False)
    print()


if __name__ == "__main__":
    sys.exit(main())
