from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import requests


@dataclass
class GitHubRepo:
    owner: str
    name: str


def parse_repo(full_name: str) -> GitHubRepo:
    s = (full_name or "").strip()
    if "/" not in s:
        raise ValueError("repo must be like 'owner/name'")
    owner, name = s.split("/", 1)
    owner = owner.strip()
    name = name.strip()
    if not owner or not name:
        raise ValueError("repo must be like 'owner/name'")
    return GitHubRepo(owner=owner, name=name)


def _headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def get_repo(token: str, repo: GitHubRepo) -> dict:
    r = requests.get(
        f"https://api.github.com/repos/{repo.owner}/{repo.name}",
        headers=_headers(token),
        timeout=20,
    )
    r.raise_for_status()
    return r.json()


def create_pull_request(
    token: str,
    repo: GitHubRepo,
    title: str,
    head: str,
    base: str,
    body: str,
    draft: bool = True,
) -> dict:
    payload = {"title": title, "head": head, "base": base, "body": body, "draft": draft}
    r = requests.post(
        f"https://api.github.com/repos/{repo.owner}/{repo.name}/pulls",
        headers=_headers(token),
        json=payload,
        timeout=20,
    )
    r.raise_for_status()
    return r.json()


def list_repos(token: str, per_page: int = 100, max_pages: int = 10) -> list[dict]:
    """
    List repos the user can access. Returns a trimmed list with fields the UI needs.
    """
    repos: list[dict] = []
    url = "https://api.github.com/user/repos"
    params = {
        "per_page": int(per_page),
        "page": 1,
        "sort": "updated",
        "direction": "desc",
        # Include repos user owns, collaborates on, or belongs to via orgs.
        "affiliation": "owner,collaborator,organization_member",
        "visibility": "all",
    }

    for _ in range(max_pages):
        r = requests.get(url, headers=_headers(token), params=params, timeout=20)
        r.raise_for_status()
        batch = r.json()
        if not isinstance(batch, list) or not batch:
            break
        for it in batch:
            if not isinstance(it, dict):
                continue
            full_name = it.get("full_name") or ""
            if not full_name:
                continue
            repos.append(
                {
                    "full_name": full_name,
                    "private": bool(it.get("private")),
                    "default_branch": it.get("default_branch") or "main",
                    "updated_at": it.get("updated_at"),
                }
            )
        params["page"] = int(params["page"]) + 1

        # If Link header indicates no next page, stop early.
        link = r.headers.get("Link") or ""
        if 'rel="next"' not in link:
            break

    return repos
