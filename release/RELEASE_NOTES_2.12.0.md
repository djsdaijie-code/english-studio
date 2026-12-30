# 拾句 2.12.0 · Windows x64

[下载安装版 EXE](https://github.com/djsdaijie-code/english-studio/releases/download/v2.12.0/EnglishStudio-2.12.0-Setup.exe) · [下载便携版 ZIP](https://github.com/djsdaijie-code/english-studio/releases/download/v2.12.0/EnglishStudio-2.12.0-win-x64-portable.zip) · [SHA-256 校验值](https://github.com/djsdaijie-code/english-studio/releases/download/v2.12.0/SHA256SUMS.txt)

两个版本都适用 64 位 Windows，无需安装 Python。选一个即可。

- **日常使用**　运行安装版，按向导安装后，从开始菜单打开「拾句」。安装向导为英文，软件界面为简体中文。
- **免安装使用**　完整解压便携版，打开 `EnglishStudio\EnglishStudio.exe`。请保留旁边的 `_internal` 文件夹。

## 这次能做什么

- 在英文原句中双击查词，查看释义、听发音、收藏单词和例句。按 Esc 回到原处。长文翻译支持逐句对照和联动滚动。
- 在「系统课程」逐句跟打，查看译文、讲解和笔记。课程草稿按课时自动保存，目录可查看完整学习遍数。
- 在「自主学习」导入一次英文文章，精读和跟打分别记录位置。也支持中文整篇打字。
- 在「复习中心」从看词跟打逐步过渡到独立拼写。答错可以重新跟打，复习计划随学习情况调整。

内含「AI 与大模型英语」「全球汽车品牌与车标英语」「币圈与区块链英语」三门公开课程，后两门仍在完善。翻译、AI 讲解和部分语音功能需要自行配置相关服务，使用时可能产生费用。

## 升级与校验

旧版 English Studio 用户请先退出程序，备份 `%LOCALAPPDATA%\EnglishStudio\` 后再升级。两版在同一 Windows 账户下共用本机数据目录。默认卸载保留学习记录，移动便携版文件夹不会带走学习记录。

本次构建未做代码签名，Windows 可能显示 SmartScreen 提示。请从本仓库下载，在下载目录打开 PowerShell，运行下方命令并与 `SHA256SUMS.txt` 中对应文件的值核对。

```powershell
Get-FileHash .\EnglishStudio-2.12.0-* -Algorithm SHA256
```
