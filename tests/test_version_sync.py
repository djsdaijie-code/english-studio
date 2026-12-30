from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from english_typing_trainer import __version__


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_application_and_packaging_versions_are_synchronized() -> None:
    project = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    package_script = (PROJECT_ROOT / "scripts" / "package.ps1").read_text(encoding="utf-8")
    version_info = (PROJECT_ROOT / "packaging" / "version_info.txt").read_text(encoding="utf-8")
    installer = (PROJECT_ROOT / "packaging" / "EnglishStudio.iss").read_text(encoding="utf-8")

    version = project["project"]["version"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", version)
    assert __version__ == version
    numeric = f"{version}.0"
    parts = tuple(map(int, numeric.split(".")))
    assert f'$Version = "{version}"' in package_script.splitlines()
    assert f'$VersionNumeric = "{numeric}"' in package_script.splitlines()
    assert f"filevers={parts}" in version_info
    assert f"prodvers={parts}" in version_info
    assert f"FileVersion', u'{numeric}'" in version_info
    assert f"ProductVersion', u'{version}'" in version_info
    assert "AppVersion={#MyAppVersion}" in installer
    assert "VersionInfoVersion={#MyAppVersionNumeric}" in installer


def test_current_source_version_matches_latest_changelog_and_docs() -> None:
    changelog = (PROJECT_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    versions = re.findall(r"^## (\d+\.\d+\.\d+) - ", changelog, re.MULTILINE)
    assert versions[0] == __version__
    assert tuple(map(int, versions[0].split("."))) > tuple(map(int, versions[1].split(".")))
    for name in ("README.md", "PROJECT_STATUS.md"):
        text = (PROJECT_ROOT / name).read_text(encoding="utf-8")
        assert f"当前源码为 `{__version__}`" in text


def test_course_versions_remain_independent_from_application_version() -> None:
    project = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    course = json.loads(
        (PROJECT_ROOT / "courses" / "ai-large-models" / "course.json").read_text(encoding="utf-8")
    )

    assert project["project"]["version"] != course["version"]
    assert course["version"] == "1.0.0"
    assert course["content_version"] == "1.0.0"
