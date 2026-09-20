# Publishing `adscrawl` to PyPI

Repository: `AdsCrawl/adscrawl-python`. Public PyPI project: `adscrawl`.

## Configure trusted publishing before the first release

The release workflow uses PyPI Trusted Publishing and does not require a long-lived API token. Sign in to PyPI, open [Publishing settings](https://pypi.org/manage/account/publishing/), and add a pending publisher with these exact values:

| Field | Value |
| --- | --- |
| PyPI project name | `adscrawl` |
| GitHub owner | `AdsCrawl` |
| Repository | `adscrawl-python` |
| Workflow | `publish.yml` |
| Environment | `pypi` |

In the GitHub repository, create an environment named `pypi`. Add required reviewers so publishing needs approval. No `PYPI_API_TOKEN` secret is needed. A pending publisher creates the PyPI project during the first successful publish.

## First publication

1. Push this repository to `AdsCrawl/adscrawl-python` with the workflow unchanged.
2. Configure the pending publisher and GitHub `pypi` environment as above.
3. Open **Actions → Publish to PyPI → Run workflow**, choose `main`, and run it.
4. Approve the `pypi` environment deployment after the build, tests, wheel installation check, and metadata validation pass.
5. Verify `https://pypi.org/project/adscrawl/` and run `python -m pip install adscrawl` in a clean environment.

The project name was unclaimed when checked through PyPI's JSON endpoint on 2026-09-20. Availability is only final when the first publication succeeds.

## Later releases

Update `CHANGELOG.md` and keep the version in `pyproject.toml` and `src/adscrawl/__init__.py` identical. Commit the release, then create and push the matching tag:

```bash
git tag v0.1.1
git push origin main v0.1.1
```

The workflow rejects a tag that does not match the package version. Published PyPI versions cannot be replaced; increment the version for every release.

## Local verification

Install development tools in a virtual environment and build both distributions:

```bash
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
python -m build
python -m twine check dist/*
python scripts/test_package.py
```

Tests use fake API responses and consume no AdsCrawl credits. The publishing workflow follows the [Python Packaging User Guide](https://packaging.python.org/en/latest/guides/publishing-package-distribution-releases-using-github-actions-ci-cd-workflows/) and uses `pypa/gh-action-pypi-publish@release/v1` with short-lived OIDC credentials.
