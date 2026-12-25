#!/usr/bin/env python3
"""
One-Command Automated Release & Public Cloud Sync Tool for UFI-410 Linux Console.

Safety-First Design:
  - Checks tracked text files for known secret formats and optional local rules.
    Never store private examples in this script. Review changes before publishing.
  - Publishes ONLY via the sanitized public branch `main` (never leaks private local
    development history from legacy branches).
  - Pushing a `vX.Y.Z` tag automatically triggers `.github/workflows/release.yml` to build
    `ufi-manager-vX.Y.Z.tar.gz`, generate SHA256SUMS, and create a GitHub Release!

Usage:
  python scripts/release.py --check
  python scripts/release.py v1.0.0 --notes "Initial public release" --push
  python scripts/release.py --bump minor --notes "Add new feature X" --push
  python scripts/release.py --bump patch --notes "Bugfix Y" --skip-screenshots --push
"""
import argparse
import base64
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT / "VERSION"
CHANGELOG_FILE = ROOT / "CHANGELOG.md"
TOKEN_FILE = ROOT / "build" / "keys" / "github_repo_token.txt"
PRIVATE_PATTERNS = ROOT / "build" / "keys" / "release_private_patterns.json"

# Strict patterns that MUST NEVER appear in any tracked public file
SECRET_PATTERNS = [
    ("OpenAI/DeepSeek/Relay API Key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("GitHub PAT", re.compile(r"\b(?:ghp|gho|github_pat)_[A-Za-z0-9_]{16,}\b")),
    ("Bilibili SESSDATA/JCT", re.compile(r"[0-9a-f]{8}%2C\d{10}%2C[0-9a-f]{5}")),
    ("Baidu Tieba BDUSS", re.compile(r"AAA[A-Za-z0-9_-]{30,}")),
    ("Private SSH/PEM Key", re.compile(r"-----BEGIN (?:OPENSSH|RSA|EC|DSA) PRIVATE KEY-----")),
]

FORBIDDEN_FILES = {
    "提示词.txt",
    PRIVATE_PATTERNS.name,
    TOKEN_FILE.name,
}
MAX_FILE_BYTES = 2 * 1024 * 1024  # 2 MB safety cap for tracked files


def run_git(*args: str, check: bool = True, capture: bool = True, env: dict | None = None) -> subprocess.CompletedProcess:
    cmd = ["git", *args]
    res = subprocess.run(
        cmd,
        cwd=str(ROOT),
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=capture,
        env=env,
    )
    if check and res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed ({res.returncode}): {(res.stderr or res.stdout or '').strip()}")
    return res


def get_tracked_files() -> list[str]:
    return [path for path in run_git("ls-files", "-z").stdout.split("\0") if path]


def audit_patterns():
    patterns = list(SECRET_PATTERNS)
    if PRIVATE_PATTERNS.exists():
        try:
            rules = json.loads(PRIVATE_PATTERNS.read_text(encoding="utf-8"))
            if not isinstance(rules, list):
                raise ValueError
            for entry in rules:
                if not isinstance(entry, list) or len(entry) != 3:
                    raise ValueError
                _, expr, ignore_case = entry
                if not isinstance(expr, str) or not expr or not isinstance(ignore_case, bool):
                    raise ValueError
                patterns.append(("local rule", re.compile(expr, re.I if ignore_case else 0)))
                # Match embedded regex source too, even when it contains escapes.
                patterns.append(("local rule source", re.compile(re.escape(expr))))
        except (OSError, ValueError, TypeError, re.error):
            raise ValueError("Invalid local release rules in build/keys") from None
    return patterns


def audit_tree(files: list[str] | None = None) -> list[str]:
    """Check current tracked files. Never echo a matching line or a private rule."""
    targets = files if files is not None else get_tracked_files()
    errors: list[str] = []
    patterns = audit_patterns()
    for rel in targets:
        if os.path.basename(rel) in FORBIDDEN_FILES or rel in FORBIDDEN_FILES:
            errors.append(f"[FORBIDDEN_FILE] {rel}")
            continue
        fp = ROOT / rel
        if not fp.is_file():
            continue
        sz = fp.stat().st_size
        if sz > MAX_FILE_BYTES:
            errors.append(f"[TOO_LARGE] {rel} ({sz / 1048576:.2f} MB > 2 MB)")
            continue
        # All tracked text, including this script, is subject to the same checks.
        if fp.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bin", ".img", ".tar", ".gz"}:
            continue
        try:
            txt = fp.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            errors.append(f"[UNREADABLE] {rel}")
            continue
        for label, pat in patterns:
            m = pat.search(txt)
            if m:
                line = txt.count("\n", 0, m.start()) + 1
                errors.append(f"[SECRET:{label}] {rel} (line {line})")
    return errors


def audit_history(*refs: str) -> list[str]:
    """Scan reachable file contents, commits and annotated tags once per object."""
    if run_git("rev-parse", "--is-shallow-repository").stdout.strip() == "true":
        return ["[INCOMPLETE] History audit requires a full clone."]
    patterns = audit_patterns()
    errors = []
    objects = run_git("rev-list", "--objects", *refs).stdout.splitlines()
    with subprocess.Popen(["git", "cat-file", "--batch"], cwd=ROOT,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        for row in objects:
            oid, _, path = row.partition(" ")
            proc.stdin.write(oid.encode("ascii") + b"\n")
            proc.stdin.flush()
            _, kind, size = proc.stdout.readline().split()
            data = proc.stdout.read(int(size))
            if proc.stdout.read(1) != b"\n":
                raise RuntimeError("Truncated Git object")
            if kind == b"tree":
                continue
            if kind == b"blob":
                if len(data) > MAX_FILE_BYTES or Path(path).name in FORBIDDEN_FILES:
                    errors.append(f"[BLOCKED] object {oid[:12]}")
                    continue
                if data.startswith(b"\x89PNG\r\n\x1a\n"):
                    continue
            text = data.decode("utf-8", errors="replace")
            if any(pattern.search(text) for _, pattern in patterns):
                errors.append(f"[SECRET] {kind.decode()} {oid[:12]}")
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("Git history scan failed")
    return errors


def parse_semver(ver: str) -> tuple[int, int, int]:
    clean = ver.strip().lstrip("vV")
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)$", clean)
    if not m:
        raise ValueError(f"Invalid SemVer '{ver}' (expected e.g. v1.1.0)")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def bump_version(cur: str, kind: str) -> str:
    maj, mn, pat = parse_semver(cur)
    if kind == "major":
        return f"{maj + 1}.0.0"
    if kind == "minor":
        return f"{maj}.{mn + 1}.0"
    return f"{maj}.{mn}.{pat + 1}"


def update_changelog(tag: str, notes: str):
    today = datetime.date.today().isoformat()
    header = f"## [{tag}] - {today}\n"
    body = notes.strip() or "- Maintenance update and improvements."
    if not body.startswith(("-", "#", "*")):
        body = f"- {body}"
    entry = f"{header}\n{body}\n\n"
    for target in (CHANGELOG_FILE, ROOT / "docs" / "en" / "CHANGELOG.md"):
        if not target.is_file() and target != CHANGELOG_FILE:
            continue
        existing = target.read_text(encoding="utf-8") if target.is_file() else "# Changelog\n\n"
        if f"## [{tag}]" in existing:
            continue
        idx = existing.find("## [")
        if idx >= 0:
            updated = existing[:idx] + entry + existing[idx:]
        else:
            updated = existing.rstrip() + "\n\n" + entry
        target.write_text(updated, encoding="utf-8")


def build_local_tarball(tag: str) -> Path:
    dist_dir = ROOT / "dist"
    dist_dir.mkdir(exist_ok=True)
    out_path = dist_dir / f"ufi-manager-{tag}.tar.gz"
    include_paths = [
        "ufi-manager",
        "scripts/deploy_ufi_manager.py",
        "scripts/build_modemmanager_uim.sh",
        "scripts/modemmanager-1.20.4-uim.patch",
        "scripts/mm-ufi-launcher.sh",
        "scripts/ufi_adb.py",
        "scripts/linux-usb-gadget",
        "HANDOVER.md",
        "docs/en",
        "scripts/usb_ssh.ps1",
        "scripts/fix_win11_usb_drivers.ps1",
        "README.md",
        "README_zh.md",
        "USER_MANUAL.md",
        "FLASH_AND_RECOVERY.md",
        "AGENT_DEV_GUIDE.md",
        "VERSION",
        "CHANGELOG.md",
        "LICENSE",
    ]
    # Build from the immutable tag, so ignored local files cannot enter the bundle.
    run_git("-c", "core.autocrlf=false", "archive", "--format=tar.gz",
            f"--output={out_path}", f"refs/tags/{tag}", "--", *include_paths)
    return out_path


def read_token() -> str:
    env_tok = os.environ.get("GITHUB_TOKEN", "").strip()
    if env_tok:
        return env_tok
    if TOKEN_FILE.is_file():
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    return ""


def github_git() -> tuple[list[str], dict]:
    """Keep the PAT out of command arguments, repository config and Git URLs."""
    cmd, env = ["git"], os.environ.copy()
    token = read_token()
    if token:
        url = run_git("remote", "get-url", "--push", "--all", "origin").stdout.strip()
        if not re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+", url):
            raise RuntimeError("Expected a single GitHub HTTPS push URL without credentials.")
        auth = base64.b64encode(f"x-access-token:{token}".encode()).decode("ascii")
        env["UFI_GIT_AUTH"] = "Authorization: Basic " + auth
        env["GIT_TERMINAL_PROMPT"] = "0"
        cmd.extend(["-c", "credential.helper=", "--config-env=http.https://github.com/.extraHeader=UFI_GIT_AUTH"])
    return cmd, env


def push_to_github(branch: str, tag: str):
    if branch != "main" or run_git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip() != "main":
        raise RuntimeError("Only main may be released")
    if run_git("rev-parse", f"refs/tags/{tag}^{{}}").stdout != run_git("rev-parse", "HEAD").stdout:
        raise RuntimeError("Tag does not match HEAD")
    cmd, env = github_git()
    print(f"[push] Publishing main and {tag} atomically...")
    result = subprocess.run(
        [*cmd, "push", "--atomic", "--no-follow-tags", "origin", "HEAD:refs/heads/main", f"refs/tags/{tag}"],
        cwd=ROOT, env=env, capture_output=True,
    )
    if result.returncode:
        raise RuntimeError("Push failed. Verify repository access and remote refs before retrying.")


def refresh_screenshots():
    """Regenerates all sanitized Desktop (1440x900) & Mobile (390x844) UI screenshots locally (zero stick load)."""
    gen_script = ROOT / "scripts" / "gen_docs_screenshots.py"
    if not gen_script.is_file():
        print("[screenshots] scripts/gen_docs_screenshots.py not found, skipping.")
        return
    print("[screenshots] Regenerating sanitized Desktop & Mobile UI gallery locally (zero stick load)...")
    res = subprocess.run([sys.executable, str(gen_script)], cwd=str(ROOT))
    if res.returncode != 0:
        raise RuntimeError(
            "Screenshot generation failed! Ensure Edge/Chrome is available locally, "
            "or re-run with --skip-screenshots for backend-only hotfixes."
        )


def main():
    ap = argparse.ArgumentParser(description="Safe automated Git & GitHub release manager for UFI-410")
    ap.add_argument("version", nargs="?", help="Explicit version (e.g. v1.0.0 or 1.1.0)")
    ap.add_argument("--bump", choices=["patch", "minor", "major"], help="Auto-increment VERSION")
    ap.add_argument("--notes", default="", help="Release notes appended to CHANGELOG.md")
    ap.add_argument("--check", action="store_true", help="Run zero-secret audit only and exit")
    ap.add_argument("--history", action="store_true", help="Check the full history of HEAD and local tags during --check")
    ap.add_argument("--build", metavar="TAG", help="Package a checked-out release tag without changing any refs")
    ap.add_argument("--skip-screenshots", action="store_true", help="Skip auto-regenerating docs/screenshots/ PNGs")
    ap.add_argument("--push", action="store_true", help="Push branch and tag to GitHub origin")
    ap.add_argument("--branch", choices=["main"], default="main", help="Public release branch")
    args = ap.parse_args()

    # 1. Always audit first
    errs = audit_tree()
    if args.history:
        errs.extend(audit_history("HEAD", "--tags"))
        if not errs:
            print("[audit] History of HEAD and local tags passed configured checks.")
    if errs:
        print("RELEASE BLOCKED — Security / Cleanliness Audit Failed:", file=sys.stderr)
        for e in errs:
            print("  -", e, file=sys.stderr)
        sys.exit(1)
    print(f"[audit] PASS: no configured rule matched in {len(get_tracked_files())} tracked files.")
    if args.build:
        if args.build != "v" + VERSION_FILE.read_text().strip():
            raise RuntimeError("Tag does not match VERSION")
        if run_git("rev-parse", f"refs/tags/{args.build}^{{}}").stdout != run_git("rev-parse", "HEAD").stdout:
            raise RuntimeError("Build tag does not match HEAD")
        print(build_local_tarball(args.build))
        return
    if args.check:
        return

    cur_ver = VERSION_FILE.read_text(encoding="utf-8").strip() if VERSION_FILE.is_file() else "1.0.0"
    if args.version:
        maj, mn, pat = parse_semver(args.version)
        new_ver = f"{maj}.{mn}.{pat}"
    elif args.bump:
        new_ver = bump_version(cur_ver, args.bump)
    else:
        new_ver = cur_ver
    tag = f"v{new_ver}"

    # Verify we are on the sanitized public branch (never accidentally push private legacy master!)
    cur_branch = run_git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if cur_branch != "main" or args.branch != "main":
        raise RuntimeError(
            f"Current branch is '{cur_branch}', expected sanitized public branch '{args.branch}'. "
            f"Switch to '{args.branch}' first so legacy private history is never pushed!"
        )

    tagged = run_git("tag", "-l", tag).stdout.strip()
    if tagged:
        if args.push and not run_git("status", "--porcelain").stdout.strip() and new_ver == cur_ver:
            if audit_history("HEAD", f"refs/tags/{tag}"):
                raise RuntimeError("Existing release history failed checks")
            push_to_github(args.branch, tag)
            return
        raise RuntimeError(f"{tag} already exists. Choose a new version.")

    # 2. Auto-refresh sanitized UI screenshots locally (zero stick load) unless explicitly skipped
    if not args.skip_screenshots:
        refresh_screenshots()

    VERSION_FILE.write_text(new_ver + "\n", encoding="utf-8")
    update_changelog(tag, args.notes)

    # Re-audit including newly modified files
    run_git("add", "-u")
    if (ROOT / "docs/screenshots").is_dir() and not args.skip_screenshots:
        run_git("add", "--", "docs/screenshots")
    errs2 = audit_tree()
    if errs2:
        print("RELEASE BLOCKED after staging:", file=sys.stderr)
        for e in errs2:
            print("  -", e, file=sys.stderr)
        sys.exit(1)

    status = run_git("status", "--porcelain", "--untracked-files=no").stdout.strip()
    if status:
        msg = f"release({tag}): {args.notes.strip() or 'publish ' + tag}"
        run_git("commit", "-m", msg)
        print(f"[git] Committed {tag} on '{args.branch}'.")

    run_git("tag", "-a", tag, "-m", f"UFI-410 Linux Console {tag}\n\n{args.notes.strip()}")
    print(f"[git] Created annotated tag {tag}.")
    history_errors = audit_history("HEAD", f"refs/tags/{tag}")
    if history_errors:
        raise RuntimeError("History audit failed: " + ", ".join(history_errors))

    tb = build_local_tarball(tag)
    print(f"[build] Local release archive ready: {tb} ({tb.stat().st_size // 1024} KB)")

    if args.push:
        push_to_github(args.branch, tag=tag)
        print(f"[done] Successfully published {tag} to GitHub! GitHub Actions will attach the release tarball automatically.")
    else:
        print(f"[done] Dry-commit complete for {tag}. Re-run with --push to publish to GitHub.")


if __name__ == "__main__":
    main()
