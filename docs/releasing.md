# Releasing Historecon

For the planned 1.0 line, close the applicable [release evidence gates](1.0-release-evidence.md) before tagging stable 1.0. Passing CI alone is not independent validation. Site integration acceptance follows public publication and remains necessary before any site-specific production claim.

1. Merge reviewed changes only after CI (unit/integration tests and wheel/sdist checks) succeeds.
2. Confirm the project name is available or owned by the maintainer on PyPI. Register a pending Trusted Publisher for a new project, or an existing Trusted Publisher for a project you own:
   - PyPI project: historecon
   - GitHub owner: panwarnalini-hub
   - Repository: historecon
   - Workflow: release.yml
   - Environment: pypi
3. Create the GitHub environment named `pypi` and configure appropriate deployment restrictions and approval if available.
4. Verify matching versions in pyproject.toml and historecon/__init__.py; finalize the changelog.
5. Locally run `python -m pip install -e ".[dev,pandas,postgres,statistics,ml,patterns]"`, `pytest`, `python -m build` and `python -m twine check --strict dist/*`.
6. On the validated main commit, create and push the matching tag (e.g. `git tag -a v0.4.0 -m "Historecon 0.4.0"` and `git push origin v0.4.0`). This triggers the real PyPI upload; do not push until ready.
7. Verify the publishing workflow, install the public release in a fresh environment, then create a GitHub release using the matching tag and changelog.

Trusted Publishing setup: https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/

PyPI versions cannot be overwritten. If the release is defective, yank if appropriate and publish a new patch version. Never commit PyPI tokens, DSNs or webhook secrets.
