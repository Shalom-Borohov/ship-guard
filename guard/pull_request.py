import json
from urllib.parse import quote

from guard.commands import CommandFailed
from guard.rules import PullRequestFacts, is_package_file

RAW_CONTENT_HEADER = "Accept: application/vnd.github.raw+json"
NOT_FOUND_MARK = "HTTP 404"


def api(run, endpoint, *options):
    return run(["gh", "api", endpoint, *options])


def every_page(run, endpoint):
    return [item for page in json.loads(api(run, endpoint, "--paginate", "--slurp")) for item in page]


def read_pull(run, repo, number):
    return json.loads(api(run, f"repos/{repo}/pulls/{number}"))


def file_text(run, repo, path, ref):
    try:
        return api(run, f"repos/{repo}/contents/{quote(path)}?ref={quote(ref)}", "-H", RAW_CONTENT_HEADER)
    except CommandFailed as failure:
        if NOT_FOUND_MARK in failure.output:
            return None

        raise


def read_facts(run, repo, number):
    pull = read_pull(run, repo, number)
    base_ref, head_sha = pull["base"]["ref"], pull["head"]["sha"]
    files = every_page(run, f"repos/{repo}/pulls/{number}/files")
    commits = every_page(run, f"repos/{repo}/pulls/{number}/commits")
    comparison = json.loads(api(run, f"repos/{repo}/compare/{base_ref}...{head_sha}"))
    changed_paths = tuple(path for file in files for path in (file["filename"], file.get("previous_filename")) if path)

    return PullRequestFacts(
        is_draft=pull["draft"],
        body=pull["body"] or "",
        head_branch=pull["head"]["ref"],
        author_emails=tuple(commit["commit"]["author"]["email"] for commit in commits),
        changed_paths=changed_paths,
        behind_by=comparison["behind_by"],
        package_texts={
            path: (file_text(run, repo, path, base_ref), file_text(run, repo, path, head_sha))
            for path in changed_paths if is_package_file(path)
        },
    )
