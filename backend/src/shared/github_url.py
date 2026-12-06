"""Parse submitted GitHub repository references and normalize lookup keys."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

_REPO_PATH = re.compile(r"/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/?")
_HOSTS = {"github.com", "www.github.com"}


@dataclass(frozen=True)
class GitHubRepository:
    owner: str
    display_name: str

    @property
    def display_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.display_name}"

    @property
    def canonical_url(self) -> str:
        return self.display_url.lower()


def parse_github_url(value: str) -> GitHubRepository:
    error = "Expected an HTTPS GitHub repository URL with an owner and repository name."
    if not value.isascii() or any(char.isspace() or ord(char) < 32 for char in value):
        raise ValueError(error)
    parsed = urlsplit(value)
    path = _REPO_PATH.fullmatch(parsed.path)
    if parsed.scheme != "https" or parsed.netloc.lower() not in _HOSTS or "?" in value or "#" in value or not path:
        raise ValueError(error)
    owner, repo = path.groups()
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if owner in {".", ".."} or repo in {"", ".", ".."}:
        raise ValueError(error)
    return GitHubRepository(owner, repo)


def repository_key(value: str) -> str:
    """Normalize repository keys while preserving support for old stored addresses."""
    try:
        return parse_github_url(value).canonical_url
    except ValueError:
        return value.rstrip("/").lower()
