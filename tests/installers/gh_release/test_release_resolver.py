import io
import json
from contextlib import contextmanager
from email.message import Message
from urllib.error import HTTPError

import pytest

from nanolayer.installers.gh_release.resolvers import release_resolver
from nanolayer.installers.gh_release.resolvers.release_resolver import ReleaseResolver


@pytest.mark.parametrize(
    "tags,expected",
    [
        # Mixed v-prefixed and unprefixed tags (e.g., astral-sh/ruff, issue #16)
        (["v0.4.10", "0.5.0", "0.15.13"], "0.15.13"),
        # Latest tag keeps its original 'v' prefix (regression guard against PR #17)
        (["0.4.10", "v0.15.13"], "v0.15.13"),
        # Uppercase 'V' prefix handled the same way
        (["V0.4.10", "0.15.13"], "0.15.13"),
    ],
)
def test_get_latest_git_version_tag_mixed_v_prefix(
    monkeypatch: pytest.MonkeyPatch, tags: list[str], expected: str
) -> None:
    monkeypatch.setattr(
        ReleaseResolver,
        "get_version_tags",
        classmethod(lambda cls, repo, release_tag_regex=None: tags),
    )

    assert ReleaseResolver.get_latest_git_version_tag("astral-sh/ruff") == expected

def test_get_latest_git_version_tag_skips_prereleases_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tags = ["v32.0", "v32.1", "v33.0-rc1", "v33.0-rc2", "v31.0-beta.1"]
    monkeypatch.setattr(
        ReleaseResolver,
        "get_version_tags",
        classmethod(lambda cls, repo, release_tag_regex=None: tags),
    )

    assert (
        ReleaseResolver.get_latest_git_version_tag("protocolbuffers/protobuf")
        == "v32.1"
    )
    assert (
        ReleaseResolver.get_latest_git_version_tag(
            "protocolbuffers/protobuf", prerelease=True
        )
        == "v33.0-rc2"
    )


def test_get_latest_release_tag_skips_prerelease_and_draft_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = [
        {"tag_name": "v33.0-draft", "prerelease": False, "draft": True},
        {"tag_name": "v33.0-rc1", "prerelease": True, "draft": False},
        {"tag_name": "v32.1", "prerelease": False, "draft": False},
        {"tag_name": "v31.0", "prerelease": False, "draft": False},
    ]

    @contextmanager
    def _fake_urlopen(url: str):
        yield io.BytesIO(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr(release_resolver, "github_urlopen", _fake_urlopen)

    assert (
        ReleaseResolver.get_latest_release_tag("protocolbuffers/protobuf") == "v32.1"
    )
    assert (
        ReleaseResolver.get_latest_release_tag(
            "protocolbuffers/protobuf", prerelease=True
        )
        == "v33.0-rc1"
    )


def test_resolve_pinned_version_without_git_uses_github_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ReleaseResolver, "_git_exists", classmethod(lambda cls: False))

    @contextmanager
    def _fake_urlopen(url: str):
        if url.endswith("/releases/tags/v1.2.3"):
            yield io.BytesIO(b'{"tag_name": "v1.2.3"}')
            return
        raise HTTPError(url, 404, "Not Found", hdrs=Message(), fp=None)

    monkeypatch.setattr(release_resolver, "github_urlopen", _fake_urlopen)

    assert ReleaseResolver.resolve("1.2.3", "example/repo") == "v1.2.3"
    with pytest.raises(ReleaseResolver.ReleaseResolverError):
        ReleaseResolver.resolve("9.9.9", "example/repo")


@pytest.mark.parametrize("use_github_api", [False, True], ids=["git-tags", "github-releases"])
def test_latest_filters_tag_family_before_selecting_channel(monkeypatch, use_github_api):
    repo = "example/multi-product"
    family = r"^cli-"
    tags = [
        "desktop-v9.0.0", "cli-v2.0.0-rc.1+build.7", "cli-v2.0.0-rc.2",
        "cli-v1.9.0-experimental.1",
    ]
    releases: list[dict[str, object]] = [{"tag_name": tag} for tag in tags]
    releases.append({"tag_name": "cli-v99.0.0", "draft": True})

    def fake_git(args, **kwargs):
        assert args == ["git", "ls-remote", "--tags", f"https://github.com/{repo}"]
        return release_resolver.subprocess.CompletedProcess(
            args, 0, stdout="".join(f"{'a' * 40}\trefs/tags/{tag}\n" for tag in tags)
        )

    @contextmanager
    def fake_api(url):
        base = f"https://api.github.com/repos/{repo}/releases"
        if url == base:
            yield io.BytesIO(json.dumps(releases).encode())
        elif url.startswith(base + "/tags/"):
            tag = url.removeprefix(base + "/tags/")
            for release in releases:
                if release["tag_name"] == tag:
                    yield io.BytesIO(json.dumps(release).encode())
                    return
            raise HTTPError(url, 404, "Not Found", hdrs=Message(), fp=None)
        else:
            raise AssertionError(f"unexpected API request: {url}")

    monkeypatch.setattr(ReleaseResolver, "_git_exists", classmethod(lambda cls: True))
    monkeypatch.setattr(release_resolver.subprocess, "run", fake_git)
    monkeypatch.setattr(release_resolver, "github_urlopen", fake_api)

    with pytest.raises(ReleaseResolver.ReleaseResolverError, match=r"No .*example/multi-product") as error:
        ReleaseResolver.resolve("latest", repo, r"^nonexistent-", use_github_api=use_github_api)
    assert repr(r"^nonexistent-") in str(error.value)
    # Falls back to prerelease when no stable release has ever existed in the tag family.
    assert ReleaseResolver.resolve(
        "latest", repo, family, use_github_api=use_github_api,
    ) == "cli-v2.0.0-rc.2"
    assert ReleaseResolver.resolve(
        "latest", repo, family, use_github_api=use_github_api, prerelease=True,
    ) == "cli-v2.0.0-rc.2"
    assert ReleaseResolver.resolve(
        tags[1], repo, family, use_github_api=use_github_api,
    ) == tags[1]
    if use_github_api:
        with pytest.raises(ReleaseResolver.ReleaseResolverError, match="cli-v99.0.0"):
            ReleaseResolver.resolve("cli-v99.0.0", repo, family, use_github_api=True)
        # A prerelease can have no prerelease marker in its Git tag.
        releases.append({"tag_name": "cli-v3.0.0", "prerelease": True})
    tags.append("cli-v1.0.0")
    releases.append({"tag_name": "cli-v1.0.0"})
    assert ReleaseResolver.resolve(
        "latest", repo, family, use_github_api=use_github_api,
    ) == "cli-v1.0.0"
