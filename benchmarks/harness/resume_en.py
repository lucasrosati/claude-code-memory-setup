"""Offline payload model of the default English /resume on a synthetic project."""
import json
from pathlib import Path

from run_payload import N_DECISIONS, N_RICH, frontmatter, is_auto, last_decisions, sections

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "resume-en.json"


def collect(project, logs):
    """logs contains (name, text) pairs in mtime order, newest first."""
    root = project.parent
    display = f"/fixture/{project.name}"
    parts = [f"vault=/fixture project={project.name} project_dir={display} logs={display}/logs"]
    visible = logs[:20]
    parts.append("\n".join(f"{'auto' if is_auto(t) else 'rich'} {f}" for f, t in visible))
    for path in (root / "CLAUDE.md", project / "_moc.md", project / "CLAUDE.md"):
        if path.is_file():
            parts.append(path.read_text(encoding="utf-8"))
    rich = [t for _, t in visible if not is_auto(t)]
    parts.extend(rich[:N_RICH])
    for _, body in visible:
        if not is_auto(body):
            break
        parts.append(frontmatter(body))
        stats = sections(body).get("Stats")
        if stats is not None:
            parts.append("## Stats\n" + stats)
    decisions = project / "architecture" / "decisions.md"
    if decisions.is_file():
        parts.extend(last_decisions(decisions.read_text(encoding="utf-8"), N_DECISIONS))
    return "\n".join(part for part in parts if part)


def fixture_payload():
    import tempfile

    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name, body in fixture["files"].items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
        # Explicit newest-first order stands in for ls -t, independent of checkout times.
        return collect(root / "demo", fixture["logs_newest_first"])
