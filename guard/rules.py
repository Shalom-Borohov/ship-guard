import json
import re
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import PurePosixPath

from guard.messages import (
    BEHIND_BASE, DRAFT, WRONG_AUTHOR_EMAIL, guarded_path, missing_closing_reference, secrets_found, wrong_branch,
)

ISSUE_BRANCH = re.compile(r"claude/issue-([1-9][0-9]*)")
CLOSING_KEYWORDS = r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#"
GUARDED_GLOBS = [".github/*", ".claude/*", "worker/*"]
GUARDED_FILE_NAMES = {".gitignore", "CLAUDE.md", "CLAUDE.local.md", ".mcp.json"}
SECRET_FILE_PREFIXES = (".env", ".dev.vars")
PACKAGE_FILE_NAMES = {"package.json", "package-lock.json"}
VERSION_KEY = "version"
LOCKFILE_PACKAGES_KEY = "packages"
ROOT_PACKAGE_KEY = ""
MISSING_TEXTS = (None, None)


@dataclass(frozen=True)
class PullRequestFacts:
    is_draft: bool
    body: str
    head_branch: str
    author_emails: tuple
    changed_paths: tuple
    behind_by: int
    package_texts: dict


def issue_number(branch):
    match = ISSUE_BRANCH.fullmatch(branch)

    return int(match.group(1)) if match else None


def closes_issue(body, issue):
    return re.search(rf"{CLOSING_KEYWORDS}{issue}\b", body, re.IGNORECASE) is not None


def file_name(path):
    return PurePosixPath(path).name


def is_package_file(path):
    return file_name(path) in PACKAGE_FILE_NAMES


def is_secret_file(path):
    return file_name(path).startswith(SECRET_FILE_PREFIXES)


def without_version(mapping):
    return {key: entry for key, entry in mapping.items() if key != VERSION_KEY}


def without_versions(manifest):
    stripped = without_version(manifest)
    packages = manifest.get(LOCKFILE_PACKAGES_KEY)

    if isinstance(packages, dict) and isinstance(packages.get(ROOT_PACKAGE_KEY), dict):
        stripped[LOCKFILE_PACKAGES_KEY] = {**packages, ROOT_PACKAGE_KEY: without_version(packages[ROOT_PACKAGE_KEY])}

    return stripped


def is_version_bump_only(base_text, head_text):
    if base_text is None or head_text is None:
        return False

    try:
        base, head = json.loads(base_text), json.loads(head_text)
    except ValueError:
        return False

    return isinstance(base, dict) and isinstance(head, dict) and without_versions(base) == without_versions(head)


def is_guarded(path, package_texts):
    if any(fnmatchcase(path, glob) for glob in GUARDED_GLOBS) or file_name(path) in GUARDED_FILE_NAMES:
        return True

    return is_package_file(path) and not is_version_bump_only(*package_texts.get(path, MISSING_TEXTS))


def branch_reasons(facts):
    issue = issue_number(facts.head_branch)

    if issue is None:
        return [wrong_branch(facts.head_branch)]

    return [] if closes_issue(facts.body, issue) else [missing_closing_reference(issue)]


def path_reasons(facts):
    paths = list(dict.fromkeys(facts.changed_paths))
    secrets = [path for path in paths if is_secret_file(path)]
    reasons = [secrets_found(secrets)] if secrets else []

    return [*reasons, *(guarded_path(path) for path in paths if is_guarded(path, facts.package_texts))]


def hold_reasons(facts, noreply_email):
    reasons = [DRAFT] if facts.is_draft else []
    reasons.extend(branch_reasons(facts))

    if any(email != noreply_email for email in facts.author_emails):
        reasons.append(WRONG_AUTHOR_EMAIL)

    if facts.behind_by > 0:
        reasons.append(BEHIND_BASE)

    return [*reasons, *path_reasons(facts)]
