import pytest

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