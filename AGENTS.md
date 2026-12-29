# 拾句项目约定

## 每次功能更新都要升版

- 用户要求每次交付功能更新时都递增应用版本，包括界面功能。一次交付中的多个改动合并升一次，完成后向用户说明升级前后的版本号。
- 优先采用用户指定的版本号。未指定时，小改进递增修订号，较大的新功能递增次版本号并将修订号归零。
- 以 `pyproject.toml` 的项目版本为准，同步 `src/english_typing_trainer/__init__.py`、`scripts/package.ps1` 和 `packaging/version_info.txt`。Windows 四段数字版本在应用版本后补 `.0`。
- 在 `CHANGELOG.md` 顶部新增本次版本和改动，更新 `README.md`、`PROJECT_STATUS.md` 的当前源码版本。保留历史版本、已有安装包和便携包的真实版本。课程内容版本和数据库结构版本独立管理。
- 交付前运行 `.venv\Scripts\python.exe -m pytest -q tests/test_version_sync.py`，并用隔离数据通过桌面源码入口核对侧栏、“关于拾句”和 Qt 应用版本。
- 本机升版无需打包、发布、打标签或推送。仅在用户另行要求时执行这些操作。
