# Releasing

A version tag on `main` starts [the release workflow](../.github/workflows/release.yml). It builds
the package, installs it on clean Windows, macOS and Linux machines, tags a sample PDF there, and
only then publishes to PyPI and creates the GitHub release. The GitHub release waits for PyPI.

## Once, before the first release

PyPI has to know which workflow may publish. No password or key is stored anywhere.

1. Sign in to PyPI and open [Publishing](https://pypi.org/manage/account/publishing/).
2. Under "Add a new pending publisher", choose GitHub and enter:

   | Field | Value |
   |---|---|
   | PyPI project name | `pdf-accessibility-review` |
   | Owner | `sahil7882` |
   | Repository name | `pdf-accessibility-review` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

3. In the repository's Settings → Environments, create `pypi` and add yourself as a required
   reviewer. Publishing then waits for your approval.

## Each release

1. Run the full quality gate, including the pipeline:
   `cd backend && uv run python ../scripts/quality_gate.py`
2. Set `version` in `backend/pyproject.toml`, run `uv lock` in `backend/`, and merge that into `main`.
3. Tag the merged commit and push the tag:

   ```bash
   git switch main && git pull
   git tag v0.1.0
   git push origin v0.1.0
   ```

4. When the installs have passed, approve the `pypi` step on the workflow's page.

A version on PyPI can't be replaced. If something is wrong with it, "yank" it on PyPI and release the
next version.

## Trying the package without releasing

Pull requests that change the package run the same build and installs, and so does "Run workflow" on
the Release page of the Actions tab. On your own computer:

```bash
cd backend
uv run python ../scripts/build_package.py
uv tool install --python 3.12 --torch-backend cpu ../dist/*.whl
python ../scripts/smoke_test_install.py ../spikes/samples/budget_embedded_untagged.pdf
```
