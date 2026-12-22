"""Build the installable package: one wheel with the review UI and the compiled tag writer inside.

Works on a copy, so the checkout never holds bundled files that could go stale:
  1. compiles the tag writer for Java 21 and later
  2. adds the built UI (frontend/dist, without source maps) and the licences of what is in it
  3. builds the wheel into dist/

Needs a JDK, Node (Corepack) and the tools from `setup`.
Usage (from backend/):  uv run python ../scripts/build_package.py [--skip-ui-build]
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from pdf_accessibility_review.tools import accessure_jar

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
JAVA_RELEASE = "21"
# Installed for tests and builds only: no part of them is in the UI bundle.
NOT_IN_UI = ("@napi-rs/", "commander")


def run(cmd: list[str], cwd: Path, **kwargs) -> subprocess.CompletedProcess:
    # shutil.which: on Windows, corepack is a .cmd file.
    program = shutil.which(cmd[0])
    if program is None:
        raise SystemExit(f"{cmd[0]} not found on PATH")
    p = subprocess.run([program, *cmd[1:]], cwd=cwd, check=False, **kwargs)
    if p.returncode:
        raise SystemExit(f"failed ({p.returncode}): {' '.join(cmd[:4])} …")
    return p


def ui_licences() -> str:
    """The licence text of every npm package in the UI. A package without one stops the build."""
    out = run(
        ["corepack", "pnpm", "licenses", "list", "--prod", "--json"],
        FRONTEND,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout
    packages = sorted(
        (p["name"], ", ".join(p["versions"]), licence, Path(p["paths"][0]))
        for licence, found in json.loads(out).items()
        for p in found
        if not p["name"].startswith(NOT_IN_UI)
    )
    parts = ["Third-party software in the review UI, with its licences.\n"]
    for name, versions, licence, folder in packages:
        texts = sorted(
            f for f in folder.iterdir() if f.name.lower().startswith(("licen", "copyr"))
        )
        if not texts:
            raise SystemExit(f"no licence text found for {name}")
        parts.append(f"{'=' * 80}\n{name} {versions} ({licence})\n{'=' * 80}\n")
        parts += [f.read_text(encoding="utf-8").strip() + "\n" for f in texts]
    return "\n".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--skip-ui-build", action="store_true", help="use frontend/dist")
    args = ap.parse_args()
    if not accessure_jar().exists():
        raise SystemExit("run `uv run python -m pdf_accessibility_review setup` first")
    if not args.skip_ui_build:
        run(["corepack", "pnpm", "build"], FRONTEND)

    with tempfile.TemporaryDirectory(prefix="pdf-review-package-") as tmp:
        stage = Path(tmp) / "backend"
        shutil.copytree(
            ROOT / "backend",
            stage,
            ignore=shutil.ignore_patterns(".venv", "tests", "__pycache__", ".*_cache"),
        )
        shutil.copy(ROOT / "LICENSE", stage / "LICENSE")
        project = stage / "pyproject.toml"
        text = project.read_text(encoding="utf-8")
        named = text.replace(
            'license = "Apache-2.0"\n',
            'license = "Apache-2.0"\nlicense-files = ["LICENSE"]\n',
        )
        assert named != text
        project.write_text(named, encoding="utf-8")
        bundled = stage / "src" / "pdf_accessibility_review" / "bundled"
        shutil.copytree(
            FRONTEND / "dist", bundled / "ui", ignore=shutil.ignore_patterns("*.map")
        )
        (bundled / "ui" / "THIRD-PARTY-LICENCES.txt").write_text(
            ui_licences(), encoding="utf-8"
        )
        sources = (ROOT / "writer" / "src" / "main" / "java").rglob("*.java")
        run(
            ["javac", "--release", JAVA_RELEASE, "-encoding", "UTF-8"]
            + ["-cp", str(accessure_jar()), "-d", str(bundled / "writer")]
            + sorted(str(p) for p in sources),
            ROOT,
        )
        run(["uv", "build", "--wheel", "--out-dir", str(ROOT / "dist")], stage)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
