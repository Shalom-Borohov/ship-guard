import unittest
from dataclasses import replace

from guard.rules import PullRequestFacts, hold_reasons, is_version_bump_only, issue_number

NOREPLY_EMAIL = "1+owner@users.noreply.github.com"
CLEAN_PATHS = ("src/app.js", "docs/specs/app.md")
BASE_PACKAGE = '{"name": "app", "version": "1.21.2", "dependencies": {"react": "19.0.0"}}'
BUMPED_PACKAGE = '{"name": "app", "version": "1.21.3", "dependencies": {"react": "19.0.0"}}'
BASE_LOCKFILE = '{"name": "app", "version": "1.0.0", "packages": {"": {"name": "app", "version": "1.0.0"}, "node_modules/react": {"version": "19.0.0"}}}'
BUMPED_LOCKFILE = '{"name": "app", "version": "1.1.0", "packages": {"": {"name": "app", "version": "1.1.0"}, "node_modules/react": {"version": "19.0.0"}}}'

CLEAN_FACTS = PullRequestFacts(
    is_draft=False,
    body="Keeps the month on screen.\n\nCloses #12",
    head_branch="claude/issue-12",
    author_emails=(NOREPLY_EMAIL, NOREPLY_EMAIL),
    changed_paths=CLEAN_PATHS,
    behind_by=0,
    package_texts={},
)


def reasons_for(**changes):
    return hold_reasons(replace(CLEAN_FACTS, **changes), NOREPLY_EMAIL)


class HoldReasonsTest(unittest.TestCase):
    def test_a_clean_pull_request_may_merge(self):
        self.assertEqual(reasons_for(), [])

    def test_a_draft_holds(self):
        self.assertEqual(reasons_for(is_draft=True), ["ה-PR עדיין draft"])

    def test_a_branch_not_named_after_one_issue_holds(self):
        for branch in ["claude/issue-12-extra", "feature/issue-12", "claude/issue-", "claude/issue-abc", "xclaude/issue-12"]:
            with self.subTest(branch=branch):
                reasons = reasons_for(head_branch=branch)

                self.assertTrue(any(branch in reason for reason in reasons))

    def test_a_missing_closing_reference_holds(self):
        self.assertEqual(reasons_for(body="Keeps the month on screen."), ["בתיאור ה-PR אין Closes #12"])
        self.assertEqual(reasons_for(body=""), ["בתיאור ה-PR אין Closes #12"])

    def test_a_closing_reference_to_another_issue_holds(self):
        for body in ["Closes #13", "Closes #120", "Fixes #1", "See #12"]:
            with self.subTest(body=body):
                self.assertEqual(reasons_for(body=body), ["בתיאור ה-PR אין Closes #12"])

    def test_any_closing_keyword_in_any_case_counts(self):
        for body in ["closes #12", "FIXES #12", "Resolves #12", "fixed: #12", "Done.\nresolved #12."]:
            with self.subTest(body=body):
                self.assertEqual(reasons_for(body=body), [])

    def test_a_commit_by_another_email_holds(self):
        self.assertEqual(reasons_for(author_emails=(NOREPLY_EMAIL, "someone@example.com")), ["יש commit שה-author email שלו הוא לא ה-noreply"])

    def test_a_branch_behind_the_base_holds(self):
        self.assertEqual(reasons_for(behind_by=2), ["ה-branch מאחורי ה-base"])

    def test_workflows_session_files_the_worker_and_ignore_rules_hold(self):
        paths = [
            ".github/workflows/ci.yml", ".github/dependabot.yml", ".claude/settings.json", "worker/src/index.ts",
            ".gitignore", "worker/.gitignore", "CLAUDE.md", "docs/CLAUDE.md", "CLAUDE.local.md", ".mcp.json",
        ]

        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(reasons_for(changed_paths=(*CLEAN_PATHS, path)), [f"נוגע ב-{path}"])

    def test_a_rename_out_of_the_worker_holds(self):
        self.assertEqual(reasons_for(changed_paths=(*CLEAN_PATHS, "src/index.ts", "worker/index.ts")), ["נוגע ב-worker/index.ts"])

    def test_secret_files_anywhere_hold_together(self):
        paths = (".env", "api/.env.local", ".envrc", "api/.dev.vars", "api/.dev.vars.staging", "src/environment.ts")

        self.assertEqual(
            reasons_for(changed_paths=(*CLEAN_PATHS, *paths)),
            ["יש קובצי סודות: .env, api/.env.local, .envrc, api/.dev.vars, api/.dev.vars.staging"],
        )

    def test_a_version_bump_does_not_hold(self):
        package_texts = {"package.json": (BASE_PACKAGE, BUMPED_PACKAGE), "package-lock.json": (BASE_LOCKFILE, BUMPED_LOCKFILE)}

        self.assertEqual(reasons_for(changed_paths=(*CLEAN_PATHS, "package.json", "package-lock.json"), package_texts=package_texts), [])

    def test_a_dependency_change_holds(self):
        changed = '{"name": "app", "version": "1.21.3", "dependencies": {"react": "19.1.0"}}'

        self.assertEqual(
            reasons_for(changed_paths=(*CLEAN_PATHS, "app/package.json"), package_texts={"app/package.json": (BASE_PACKAGE, changed)}),
            ["נוגע ב-app/package.json"],
        )

    def test_a_package_file_without_its_texts_holds(self):
        self.assertEqual(reasons_for(changed_paths=(*CLEAN_PATHS, "package.json")), ["נוגע ב-package.json"])

    def test_a_new_or_deleted_package_file_holds(self):
        for package_text in [(None, BUMPED_PACKAGE), (BASE_PACKAGE, None)]:
            with self.subTest(package_text=package_text):
                reasons = reasons_for(changed_paths=(*CLEAN_PATHS, "package.json"), package_texts={"package.json": package_text})

                self.assertEqual(reasons, ["נוגע ב-package.json"])

    def test_every_reason_is_listed(self):
        reasons = reasons_for(is_draft=True, behind_by=1, author_emails=("someone@example.com",), changed_paths=(".env", ".github/x.yml"))

        self.assertEqual(len(reasons), 5)


class VersionBumpOnlyTest(unittest.TestCase):
    def test_a_package_json_that_only_bumps_the_version_is_a_version_bump(self):
        self.assertTrue(is_version_bump_only(BASE_PACKAGE, BUMPED_PACKAGE))

    def test_a_lockfile_that_only_bumps_both_version_fields_is_a_version_bump(self):
        self.assertTrue(is_version_bump_only(BASE_LOCKFILE, BUMPED_LOCKFILE))

    def test_a_dependency_change_is_not_a_version_bump(self):
        base = '{"version": "1.0.0", "packages": {"": {"version": "1.0.0"}, "node_modules/react": {"version": "19.0.0"}}}'
        head = '{"version": "1.1.0", "packages": {"": {"version": "1.1.0"}, "node_modules/react": {"version": "19.1.0"}}}'

        self.assertFalse(is_version_bump_only(base, head))
        self.assertFalse(is_version_bump_only('{"version": "1.0.0", "scripts": {}}', '{"version": "1.0.1", "scripts": {"postinstall": "x"}}'))

    def test_a_new_deleted_or_unreadable_file_is_not_a_version_bump(self):
        self.assertFalse(is_version_bump_only(None, '{"version": "1.0.0"}'))
        self.assertFalse(is_version_bump_only('{"version": "1.0.0"}', None))
        self.assertFalse(is_version_bump_only('{"version": "1.0.0"}', "not json"))
        self.assertFalse(is_version_bump_only("[]", "[]"))


class IssueNumberTest(unittest.TestCase):
    def test_reads_the_issue_number_from_the_branch(self):
        self.assertEqual(issue_number("claude/issue-12"), 12)

    def test_any_other_branch_has_no_issue_number(self):
        for branch in ["claude/issue-12-extra", "claude/issue-", "claude/issue-012", "main"]:
            with self.subTest(branch=branch):
                self.assertIsNone(issue_number(branch))


if __name__ == "__main__":
    unittest.main()
