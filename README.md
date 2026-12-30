# <img src="resources/icons/shiju.svg" width="42" height="42" align="absmiddle" alt=""> 拾句

拾句习语，读懂英文。

拾句是一款桌面英语学习应用。你可以跟着系统课程逐句练习，也可以导入自己的文章，边读边查词，再回到原句里复习生词。学习进度保存在本机，还支持中文五笔整篇练习。

**Windows x64 · 2.12.0**　[下载安装版](https://github.com/djsdaijie-code/english-studio/releases/download/v2.12.0/EnglishStudio-2.12.0-Setup.exe) · [下载便携版](https://github.com/djsdaijie-code/english-studio/releases/download/v2.12.0/EnglishStudio-2.12.0-win-x64-portable.zip) · [发行说明与校验值](https://github.com/djsdaijie-code/english-studio/releases/tag/v2.12.0)

[安装与运行](#安装与运行) · [功能说明](#功能) · [更新日志](CHANGELOG.md) · [隐私说明](PRIVACY.md)

## 从查词到复习

读到 *The street was quiet, and the air smelled fresh.* 时，双击 **fresh** 就能查看释义、听发音。点「加入生词」保存这个词，按 Esc 回到刚才的位置。

![在个人书架上双击 fresh，随手词典同时显示词义、原句和译文](docs/screenshots/dictionary.png)

下次复习 **fresh** 时，还能看到这条原句。拾句会根据答题记录调整题型，从看词跟打逐步过渡到独立拼写。

| 今日复习 · 在原句里练习生词 | 自主学习 · 同一篇文章可精读或跟打 |
| --- | --- |
| ![看词跟打时显示 fresh 的音标、中文释义和收藏时的例句](docs/screenshots/word-review.png) | ![自主学习页提供英文跟打、英文精读和中文打字，并显示每篇文章的进度](docs/screenshots/self-study.png) |
| **逐句学习 · 看讲解，随手记笔记** | **学习统计 · 分开查看打卡和任务进度** |
| ![系统课程单句练习，左侧显示译文和讲解，右侧是自动保存的课程草稿本](docs/screenshots/lesson.png) | ![本周学习时长柱状图、打卡天数、学完课时、复习词数和打字正确率](docs/screenshots/statistics.png) |

以上为拾句 2.12.0 的实际运行截图，文章、释义和学习记录均为演示数据。点击图片可查看大图。

## 技术基线

拾句原名 English Studio，保留了原内部包名、`EnglishStudio.exe`、安装升级标识、数据目录与 API Key 凭据标识。已有文章、学习进度、缓存和密钥继续使用原位置。

- Python `>=3.14,<3.15`，当前验证环境 Python 3.14.6
- PySide6 6.11.1
- SQLite（标准库 `sqlite3`），schema version 13
- pytest 9.1.1；PyInstaller 6.21.0
- 当前源码为 `2.12.0`，Windows x64 正式版为 [2.12.0](https://github.com/djsdaijie-code/english-studio/releases/tag/v2.12.0)。Windows 构建使用 `scripts/package.ps1`，Apple Silicon Mac `2.3.0` 测试版见 [Mac 构建与安装](docs/macos-build.md)

## 功能

- 点主侧栏左下角的“设置”或按 `Ctrl+,` 打开五个分类的设置弹窗。练习中打开会暂停计时，关闭后恢复原状态。切换分类会保留改动，点“保存”统一写入。密钥保存、删除及备份、恢复、清理缓存独立生效。

- 首页会打开最近还没完成的英文精读、文章打字或课程。精读回到书签所在句，打字回到保存位置，课程进入推荐的下一课。下方“最近学习”保留三个入口，可以重新精读或再练一遍。首页记录不受文章库搜索条件影响。
- 首页“今日任务”有单词复习和完成一节课两项。打开课程或只练了部分句子不计完成。没有可复习卡时，复习项显示“无需复习”，学完一节课即可完成当天任务。“本周记录”用半圆表示完成一项，对勾表示两项全完成。时长打卡单独统计，满 15 分钟自动打卡。
- “系统课程”优先显示最近练习的课程，自动展开上次学习的课时。“定位当前课”可跳到推荐进度。
- “自主学习”统一管理英文跟打、英文精读和中文打字。点文章标题打开书架，查看上次位置、前后文和本地缓存译文。点行尾按钮直接继续。英文 TXT 和粘贴的英文都可在同一篇上切换精读与跟打，两个位置分别保存。跟打可选逐句或连续，中文使用整篇练习。操作菜单保留查看全文、重命名、重新检测、英文分段和删除。
- “复习中心”提供生词本、收藏句子、学习笔记和最近 7 天的专项练习。开始时可调整练习范围，生成后自动保存。生词本保留按本复习、自由练习和加练生词。
- “学习统计”支持本周、本月和全部。课时按完成事件计次，复习单词按时段内智能复习评分的词形归并去重。打字正确率按有效英文练习及有成绩的课程结算取平均，旧课时缺少的成绩不追补。打卡按原记录统计，任务全完成要求同日完成课时和单词任务（含无需复习）。速度和错误分析位于“查看明细”，其中可打开“练习记录”。
- 首页、复习中心和生词本共用当天复习进度。先排 FSRS 到期卡，再在每日新词额度内优先安排昨天收藏的词，然后安排更早的待学词。今日新增词从明天起进入每日安排。首次开始时保存本轮卡片清单，按本切换或重开软件都沿用原进度。拼写卡和词义卡保留各自的调度，同一个词每天只安排一道题、评分一次。

- 从右上角或按 Ctrl+D 打开随手词典，按 Esc 返回。可拖动、置顶、改变大小。输入单词、词组或句子后按 Enter 查询。双击可选英文可直接查词并带入原句和已有译文。点击空白搜索框可重查或清空历史。数据目录的 `dictionary.ini` 记录窗口位置、尺寸与最近 12 次不同的单词或词组查询。
- 选择“单词本”可展开或收起左栏，按单词本、关键词和掌握状态筛选。新收藏的生词按原有每日额度和 FSRS 计划安排，已收录的词显示所属单词本。可标为已掌握、撤销或重新加入复习。
- 长文翻译支持最多 20,000 字符。粘贴后按 Ctrl+Enter 逐句翻译，对照阅读、调速朗读、收藏单句或复制译文。双击查词后按 Esc 回到原位置。输入和粘贴本身不联网。主动查询、双击查词或朗读时按需访问现有服务，复用本地缓存。长文可能分多次请求并产生费用。

- 英文精读：首页和“自主学习”提供入口，粘贴标题、正文和可选来源网址，整理预览后自动拆句；逐句显示中文意思与重点表达，支持朗读、收藏单词、上一句/下一句和可选打字练习。翻译复用现有缓存，阅读位置独立于打字进度保存，无需新增数据库迁移。

- 我的文章：中文路径 TXT 导入、编辑确认、编码识别、内容去重、全文单段保存、搜索、重命名、软删除和手动重新分段；配置 DeepSeek 后，导入会异步检查格式、拼写和单词错误，已有文章也可重新检测并由用户确认是否应用。
- 中文五笔：首页和“自主学习”中的“中文打字”均可进入；填写标题并粘贴整篇正文后不自动分段，练习接收 Windows 中文输入法提交，速度按正确汉字数显示为“字/分钟”，标点和换行仍参与逐字符正确率。
- 练习：普通连续模式、逐句学习模式、可见错误输入、Backspace、暂停、进度恢复和实时指标；连续模式可按当前句显示已有中文翻译缓存，并可临时隐藏。
- 逐句学习：可靠拆句并移除句首、句尾空格/Tab/换行，首个有效输入开始计时、无输入自动暂停、句后学习暂停、Enter 下一句和每句成绩保存。
- 课程草稿按课程和学习日（Day）保存。单句和整段练习共用同一张连续滚动的草稿纸，自动记住光标和滚动位置。切换右侧学习日可以回看或编辑其他草稿，左侧练习不变。导出 PDF 时可选择当前查看的学习日或按顺序导出整门课有内容的草稿。
- 首次打开课程草稿本时，如有旧课程分页，拾句会先在本地数据目录的 `backups` 下创建 `before-course-drafts-*.db` 备份，再按旧页顺序合并同一学习日的内容。旧页保留在原表，后续课程草稿使用 `course_drafts` 表。文章草稿仍可分页。
- 课程单句打完后，译文、讲解和笔记分区显示。按 F2 展开或收起讲解，按空格重听，按 Enter 继续。整段回顾保留笔记汇总，不自动请求整段讲解。
- 翻译：DeepSeek 异步按需翻译、前后句上下文、全局句子缓存、重点表达、人工编辑、重试及整篇后台翻译。
- 音频：单词优先使用 Free Dictionary 发音，缺失时由 MiniMax 生成；逐句、连续和课程练习支持小喇叭播放、预取、句末自动播放和 Space 重听，并复用本地缓存与 QtMultimedia 播放。
- 单词学习：在逐句或连续练习原文中双击查词，选中单词后可通过右键“加入单词本”；Free Dictionary 提供音标、英文释义和词典音频，DeepSeek 只结合当前来源句生成简短中文语境讲解。
- 单词练习：支持 3/5/10 次重复打字、原句填空，以及“看英文回忆中文”后由用户自评；中文表达不做机械逐字判错。
- 文章导入不会自动加入或展示全文单词；用户可在文章预览、逐句或连续练习原文中主动选择单词并加入单词本。“当前文章已收藏”只显示用户亲自收藏的词，右下角小书本可随时打开单词本。
- 单词学习按当前筛选结果生成队列，默认排除已掌握词；完成目标次数后自动进入下一个，支持上一个、跳过、下一个和本轮结果。
- 学习管理：历史记录、单次详情、学习统计、错误分析、错词/错误字符/原句专项练习、生词本和间隔复习。
- 首页时长卡显示有效学习时间、学习目标、连续打卡和本月打卡天数。悬停可查看等级、经验和成就。90 秒无学习行为后自动停止计时，网络等待和非学习页面停留不计入。
- 单句打完后点单词上方的星标，可在对应单词下看到本句词义。完整词组的释义保留在下方，点击词组释义仍可朗读或收藏。启用“设置 → 单词复习 → 收藏后自动获取讲解”时，收藏或再次遇到原句中缺少释义的星标词，优先使用本地释义，仍缺失才将单词与对应英文原句发给 DeepSeek，可能产生费用。历史收藏只在原句再次出现时检查。阅读或预览文章中主动收藏有明确原句的生词，也会按此开关补义。
- 右键已收藏的单词、星标或中文，选择“重新获取释义”可单独请求 DeepSeek。复习中心“生词本”列表里也能右键英文或中文，遇到多个来源时可指定原句。查询期间可按 Enter 继续，联网失败不会清除旧释义，手动填写的释义受保护。
- 生词本和复习优先使用当前来源的已有释义。缺少释义时，程序根据原句、对应译文和本地词表自动补义。如需联网补充，可开启「设置 → 单词复习 → 复习时补充释义」。该选项默认关闭，开启后只在跟打时将仍缺释义的当前词和对应英文原句发给 DeepSeek，可能产生费用。成功后按来源保存，不覆盖手动释义。
- 今日复习从看词跟打三遍开始，逐步过渡到听音选词、看词选义、辅助拼写和独立拼写。连续两次不求助答对升一级，答错后看答案跟打三遍，下次降低一级。用字母提示或切换辅助拼写会按求助记录，重听不扣分。选择题支持 A/B/C/D，输入后按 Enter。跳过的词仍需复习，稍后复习会推迟 10 分钟。发音沿用现有词典与语音设置，自动朗读未缓存的词可能调用已配置的语音服务并产生费用。FSRS 仍保存后续到期时间，想继续复习可用“专项练习 → 加练生词”。“自由练习”按当前生词列表顺序学习。错键练习保留在“专项练习 → 错误字符”。
- AI 朗读：单词优先使用 Free Dictionary 音频，缺失时回退 MiniMax；逐句和课程练习支持小喇叭播放、Space 重听、输入期间预取及句末自动播放。
- 在“系统课程”左侧选择课程，右侧按阶段展开目录。按课名、单元名或天数搜索，也可以筛选已完成和未完成的课。点击“定位当前课”清除筛选并回到推荐课。点击课名查看详情，点击右侧按钮直接开始或复习。目录、首页和草稿本按整门课连续编号，学习记录仍按原有标识保存。
- 课时旁的“已学几遍”只统计完整练习。悬停查看首次和最近学习日期、累计有效输入时间及各遍正确率的平均值，点击切换“已熟练”。中断后可接着练。旧版进度仅在课时已完成且有本课单句记录时计一遍，缺少完整计时或成绩的轮次不参与这两项统计。
- 产品界面：简体中文、浅色/深色主题和专注练习布局。

## 安装与运行

Windows 用户从上方选择一个版本即可，无需安装 Python。升级前请先退出拾句并备份 `%LOCALAPPDATA%\EnglishStudio\`。

- **安装版** 运行 `EnglishStudio-2.12.0-Setup.exe`，按向导安装到当前用户目录，之后从开始菜单打开「拾句」。默认卸载保留学习记录。
- **便携版** 把 ZIP 完整解压到新文件夹，打开 `EnglishStudio\EnglishStudio.exe`。请保留同目录下的 `_internal` 文件夹。

两版在同一 Windows 账户下共用本机学习记录。复制便携版文件夹不会带走学习记录。

### 从源码运行

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe .\main.py
```

也可运行 `powershell -ExecutionPolicy Bypass -File .\scripts\run.ps1`。

## 自行构建 Windows 发布版

请在只含公开源码和公开课程的干净副本中构建。打包脚本会复制整个 `courses` 目录，包括被 Git 忽略的文件。

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\package.ps1
```

脚本生成 `release/EnglishStudio-2.12.0-win-x64-portable.zip` 和 `SHA256SUMS.txt`。生成安装版还需 Inno Setup 6。仅构建便携版时，在命令末尾加 `-SkipInstaller`。

## Mac 测试版

提供原生 Apple Silicon（M 系列）构建，使用“拾句”名称和新图标，产物为 `.app`、DMG 与 ZIP。Mac 数据保存在 `~/Library/Application Support/EnglishStudio/`，Key 通过 macOS 钥匙串保存；不随应用一起分发。

在 Mac 中安装 Python 3.14 后，可用 `.venv/bin/python main.py` 从源码运行，或使用 `scripts/package_macos.py` 构建。测试包没有 Apple Developer ID 签名与公证，macOS 27.2、实际音频与输入法体验需用户实机验收。具体命令见 [Mac 构建与安装](docs/macos-build.md)。

首个 `2.3.0` Apple Silicon 测试包已完成原生构建：[下载 Actions 测试产物](https://github.com/djsdaijie-code/english-studio/actions/runs/41391233552/artifacts/13117921353)（需要登录 GitHub，有效期至 2027-01-31）。下载后打开其中的 DMG，将“拾句.app”拖入 Applications；运行打包版无需安装 Python。验证结果和 SHA-256 见 [交付报告](docs/macos-delivery-2.3.0.md)。这不是新的正式 GitHub Release。

## 数据与隐私

正式数据目录为 `%LOCALAPPDATA%\EnglishStudio\`，包含数据库、日志和迁移备份。首次启用新目录时会复制旧 `%LOCALAPPDATA%\EnglishTypingTrainer\` 数据，验证后保留旧目录不删除。翻译缓存保存在 `typing_trainer.db` 的 `sentence_translations` 表；DeepSeek API Key 使用 Windows Credential Manager 保存，不进入数据库、配置文件或日志。

MiniMax API Key 在设置的“翻译与语音”中配置，独立保存到 Windows Credential Manager 的 `English Studio/MiniMax TTS` 凭据。音频文件保存在 `%LOCALAPPDATA%\EnglishStudio\audio_cache\`，索引位于 `tts_audio_cache`。相同文本、模型、音色和生成参数会直接复用缓存，不会再次请求或收费；设置页可查看数量/大小并清空缓存。

单词标准数据和中文讲解分开保存在 `vocabulary_entries` 与 `vocabulary_contexts`。Free Dictionary 请求只发送查询单词；DeepSeek 只接收单词、当前来源句和最多三条精简英文释义；MiniMax 只接收需要生成标准发音的单词或来源句。Key 不进入 SQLite、配置文件或日志。词典音频会下载到现有 `audio_cache/`，后续离线直接播放；词典无音频时回退到 MiniMax。

已缓存词条在离线时仍可查看音标、释义、中文讲解、来源句并完成三种练习；未缓存词条可先收藏，联网后再补充。FSRS 复习不依赖网络，默认期望保持率为 90%，可在设置中选择 85% / 90% / 93%；每日新词上限为 10 / 20 / 30。旧的 `next_review_at` 只作为首次 FSRS 建卡的到期参考，不会伪造复习历史。

MiniMax 语音生成可能按字符产生费用，具体以 [MiniMax 官方语音价格页面](https://platform.minimax.io/docs/guides/pricing-speech) 为准，程序不写死价格。单词优先使用 Free Dictionary 音频，缺失时回退 MiniMax；句子 AI 朗读由 MiniMax 生成；已缓存内容可离线复用。

课程单句的“自动讲解”默认开启，可在“本句讲解”右侧关闭，设置会保存在本机。已有讲解从数据目录的 `sentence_notes/` 读取。未命中缓存且已配置 DeepSeek 时，程序只把当前英文原句和讲解指令发给 DeepSeek，可能产生费用。普通文章的讲解仍需手动展开。“本句笔记”默认使用本地内容，点“AI 补充”会单独请求一次。点旁边的下拉箭头，可选择在本次练习中自动补充笔记。

按句翻译仅发送当前句及可选前后句。文章校对会在用户已配置 DeepSeek Key 时，将新导入或主动重新检测的文章按安全边界分块发送给 DeepSeek；建议只在用户确认后应用。使用这些在线能力即表示相关文本会发送给所选服务商；离线时仍可读取已有缓存，文章导入本身不会因校对不可用而失败。

开发与验收必须使用隔离目录：

```powershell
$env:ENGLISH_TYPING_TRAINER_DATA_DIR = "$env:TEMP\EnglishStudio-isolated"
.\.venv\Scripts\python.exe .\main.py
```

## 测试

```powershell
.\.venv\Scripts\python.exe -m pytest --basetemp .\tmp_pytest -v
```

测试使用临时数据库和 fake provider，不访问真实凭据或付费 API。测试数量以实际 pytest 输出为准，本次结果记录在 `PROJECT_STATUS.md`。

## 数据库迁移

在设置中恢复数据库时，程序先在临时副本上升级和校验备份，检查数据库完整性、外键以及所需表和字段。通过检查后，程序会为当前数据创建独立的安全备份，再恢复所选数据库。运行中的翻译或词典任务结束后才能执行恢复。数据库备份不包含音频文件和系统凭据。

迁移由 `src/english_typing_trainer/database/migrations.py` 管理，v1-v12 数据库可顺序升级到 v13。升级旧库前会通过 SQLite backup API 在数据目录的 `backups\` 中创建备份；迁移使用事务，失败回滚。v12 新增课程 enrollment 与稀疏 Item 状态，v13 新增按能力拆分的活动、数值尝试历史和课程 FSRS 卡/日志；两者都不复制课程正文，也不改变 WPM 计时或既有普通练习记录。真实用户库应先用 `scripts/verify_schema13_migration.py` 对仓库外副本验证，流程见 `docs/course-release-hardening.md`。

## 已知限制

- Windows 2.12.0 未做代码签名，可能出现 SmartScreen 提示。请核对下载来源和 [SHA-256 校验值](https://github.com/djsdaijie-code/english-studio/releases/download/v2.12.0/SHA256SUMS.txt)。macOS 仍为 2.3.0 测试版。
- 真实 DeepSeek 调用需要用户自己的 API Key；自动测试只使用 mock provider。
- 中途退出时保存 session 级字符进度；已完成句子保存 `sentence_attempts`，未完成句子暂不单独保存 attempt。
- 真人连续输入和真实 API 联调必须由用户按人工验收清单完成，自动化不能替代。

升级或迁移电脑前，请先退出程序并完整备份 `%LOCALAPPDATA%\EnglishStudio\`，避免遗漏 SQLite 的 WAL/SHM 文件。详细隐私说明见 [PRIVACY.md](PRIVACY.md)，开源与贡献说明见 [LICENSE](LICENSE) 和 [CONTRIBUTING.md](CONTRIBUTING.md)。
