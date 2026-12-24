"""CI/CD pipeline status tool — GitHub Actions."""

import os
import requests
from strands import tool

GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")


def _gh_headers():
    h = {"Accept": "application/vnd.github.v3+json"}
    if GITHUB_TOKEN:
        h["Authorization"] = f"token {GITHUB_TOKEN}"
    return h


@tool
def get_pipeline_status(repo: str, limit: int = 5) -> dict:
    """Get recent GitHub Actions workflow runs for a repo.
    repo: 'owner/repo' format, e.g. 'myorg/myapp'."""
    try:
        resp = requests.get(
            f"https://api.github.com/repos/{repo}/actions/runs",
            headers=_gh_headers(),
            params={"per_page": limit},
            timeout=10,
        )
        resp.raise_for_status()
        runs = resp.json().get("workflow_runs", [])
        return {
            "repo": repo,
            "runs": [
                {"id": r["id"], "name": r["name"], "status": r["status"],
                 "conclusion": r.get("conclusion", ""),
                 "branch": r["head_branch"],
                 "created": r["created_at"],
                 "url": r["html_url"]}
                for r in runs
            ],
        }
    except requests.RequestException as e:
        return {"error": str(e)}


@tool
def get_failed_pipeline_logs(repo: str, run_id: int) -> str:
    """Get logs from a failed GitHub Actions workflow run.
    repo: 'owner/repo', run_id: the workflow run ID."""
    try:
        # Get jobs
        resp = requests.get(
            f"https://api.github.com/repos/{repo}/actions/runs/{run_id}/jobs",
            headers=_gh_headers(),
            timeout=10,
        )
        resp.raise_for_status()
        jobs = resp.json().get("jobs", [])

        failed = [j for j in jobs if j.get("conclusion") == "failure"]
        if not failed:
            return "No failed jobs found in this run."

        # Get failed steps
        results = []
        for job in failed[:3]:
            steps = [s for s in job.get("steps", []) if s.get("conclusion") == "failure"]
            results.append(
                f"Job: {job['name']} — Failed steps: "
                + ", ".join(s["name"] for s in steps)
            )
        return "\n".join(results)
    except requests.RequestException as e:
        return f"Error: {e}"
