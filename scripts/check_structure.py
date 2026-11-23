"""Structure checks for the you-bench repository.

The structure check verifies the repository contract that the rest of the
documentation depends on: the required files exist, `CLAUDE.md` is a relative
symlink to `AGENTS.md`, no hosted CI workflow directory exists, and no tracked
source or documentation file carries an absolute home path.
"""

from pathlib import Path

from scripts.common import git_tracked_files

FORBIDDEN_ABSOLUTE_PREFIX = "/" + "Users" + "/"

REQUIRED_DOCS = (
    "AGENTS.md",
    "CLAUDE.md",
    "CONTRIBUTING.md",
    "README.md",
    "docs/architecture.md",
)

SOURCE_SUFFIXES = frozenset(
    {".cfg", ".ini", ".json", ".md", ".py", ".sh", ".toml", ".txt", ".yaml", ".yml"}
)

SOURCE_NAMES = frozenset({"AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "README.md", "Makefile"})

EXTENSIONLESS_SOURCE_NAMES = frozenset({"justfile"})

SKIPPED_DIRECTORIES = frozenset(
    {
        ".git",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".sindexer",
        ".uv-cache",
        ".venv",
        ".worktrees",
        "__pycache__",
        "build",
        "dist",
        "runtime",
        "venv",
    }
)


def check(repo_root: Path | str) -> list[str]:
    """Run the structure checks and return one finding per problem found.

    Args:
        repo_root: The repository root to inspect.

    Returns:
        The findings; an empty list means the repository satisfies the
        structure contract.
    """
    root = Path(repo_root)
    findings: list[str] = []
    findings.extend(_check_required_files(root))
    findings.extend(_check_claude_symlink(root))
    findings.extend(_check_no_workflow_directory(root))
    findings.extend(_check_no_absolute_paths(root))
    return findings


def _check_required_files(root: Path) -> list[str]:
    findings: list[str] = []
    if not (root / "AGENTS.md").is_file():
        findings.append("AGENTS.md is missing")
    if not (root / "docs" / "architecture.md").is_file():
        findings.append("docs/architecture.md is missing")
    return findings


def _check_claude_symlink(root: Path) -> list[str]:
    findings: list[str] = []
    claude = root / "CLAUDE.md"
    if not claude.is_symlink():
        findings.append("CLAUDE.md is not a symlink to AGENTS.md")
        return findings
    target = claude.readlink()
    if target.is_absolute():
        findings.append("CLAUDE.md symlink target must be relative, found an absolute target")
    if target.as_posix() != "AGENTS.md":
        findings.append(
            f"CLAUDE.md symlink target must be exactly AGENTS.md, found {target.name!r}"
        )
    if not claude.exists():
        findings.append("CLAUDE.md symlink target does not exist")
    return findings


def _check_no_workflow_directory(root: Path) -> list[str]:
    workflows = root / ".github" / "workflows"
    if workflows.exists():
        return ["`.github/workflows` exists; this repository forbids hosted CI"]
    return []


def _check_no_absolute_paths(root: Path) -> list[str]:
    findings: list[str] = []
    for relative in _source_files(root):
        path = root / relative
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            if FORBIDDEN_ABSOLUTE_PREFIX in line:
                findings.append(f"{relative}:{number} contains an absolute home path")
    return findings


def _source_files(root: Path) -> list[str]:
    tracked = git_tracked_files(root)
    candidates = list(tracked) if tracked is not None else _walk_source_files(root)
    selected = {relative for relative in candidates if _is_source_file(relative)}
    for required in REQUIRED_DOCS:
        if (root / required).is_file():
            selected.add(required)
    return sorted(selected)


def _is_source_file(relative: str) -> bool:
    path = Path(relative)
    if path.suffix in SOURCE_SUFFIXES:
        return True
    if path.name in SOURCE_NAMES:
        return True
    if not path.suffix and path.name in EXTENSIONLESS_SOURCE_NAMES:
        return True
    return False


def _walk_source_files(root: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if any(part in SKIPPED_DIRECTORIES for part in relative.parts):
            continue
        if not path.is_file():
            continue
        if _is_source_file(relative.as_posix()):
            found.append(relative.as_posix())
    return found
