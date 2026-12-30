# 项目状态

## 本机日常运行

Windows 桌面“拾句”快捷方式从项目根目录使用 `.venv\Scripts\pythonw.exe` 启动 `workspace_data/launch_local.pyw`，由它加载 `main.py`。本机日常更新直接验证源码，默认不重新打包。功能或界面修改后重启拾句即可生效，课程内容修改后可在“系统课程”中点击刷新。需要交付便携版或安装包时再单独构建。

## 当前阶段

拾句当前源码为 `2.12.0`。随手词典支持双击查词、单词本侧栏与双语逐句对照。窗口位置和近期查词保存在本机数据目录。生词沿用现有复习计划。设置已改为可拖动、可缩放的五分类弹窗，从侧栏左下角或 `Ctrl+,` 打开。练习中暂时停止计时，保留输入和焦点。密钥独立管理，试听使用所选音色和语速。自主学习新增统一的文章列表和个人书架。英文跟打与精读共用正文，各自保存学习位置。书架预览仅读取本地数据。中文仍按整篇练习。原练习记录在“学习统计 → 查看明细”中。Windows x64 [2.12.0 正式版](https://github.com/djsdaijie-code/english-studio/releases/tag/v2.12.0) 提供安装版、便携版和 SHA-256 校验值。两版沿用原内部标识、数据目录和系统凭据名称。此前的 Windows 2.0.0 正式版与本地 2.5.1 便携测试版保留。Apple Silicon 测试版仍为 `2.3.0`。

2.5.1 将内置课程改为双栏目录。左侧搜索和选课，右侧按阶段、单元和天浏览，从对应课次直接开始、继续或复习。课程目录的状态读取按课程批量执行。课程资源与数据库结构不变。

2.5.0 新增首页跨模式续学和最近学习入口，修正打字、计时与复习队列，优化课程统计和整篇翻译，强化数据库恢复。详见 [更新日志](CHANGELOG.md)。保留随手词典、英文精读、中文五笔与内置课程。“AI 与大模型英语” `1.0.0` 当前为 `reviewed`；“全球汽车品牌与车标英语” `0.1.1` 与“币圈与区块链英语” `0.1.0` 当前为 `draft`，三门课程均未设为 `published`。

## 架构与目录

- `typing_engine`：逐字符输入判定与基础指标。
- `services/sentence_*`：拆句、懒生成和集中式计时状态机。
- `services/translation_*`、`services/article_proofreading.py`：句子翻译缓存，以及 DeepSeek 文章格式/拼写校对和安全分块请求。
- `services/learning_*`：有效学习时间状态机、档位、等级和成就计算。
- `database`：标准库 SQLite、事务、v1-v13 迁移和 repository。
- `courses`、`services/course_progress.py`、`services/course_learning.py` 与 `services/course_capabilities.py`：只读课程加载、stable key 状态关联、按能力动态进度、不持久化正文的课程会话，以及 AI 朗读/词汇适配；课程规范 `1.1` 另支持经过路径与 SVG 安全校验的可选视觉提示。
- `scripts/qa_course_content.py`：独立课程内容 QA，检查规模、状态、句长、重复、核心词与句型、Day 活动和原 stable key 保留；不参与运行时业务。
- `services/migration_verification.py` 与 `scripts/verify_schema13_migration.py`：只读源、SQLite Backup API、副本迁移、完整性与行数一致性验证。
- `services/fsrs_review.py`：FSRS profile、UTC 调度、评分、今日队列和延后处理。
- `ui`：连续练习、逐句学习、课程列表/层级/Day 浏览、课程打字会话、翻译面板、AI 朗读、设置及本地数据管理入口。
- `tests`：临时数据库、fake clock、mock provider 和 UI 烟测。

## 数据库

当前 schema version 为 13。v8 新增 `daily_learning_stats`、`learning_events`、`achievements` 和 `profile_progress`；v9 新增普通词汇 FSRS；v10 与 v11 的旧听写、跟读历史表仅为升级兼容保留，当前产品不再提供对应入口或写入新记录；v12 新增只保存 enrollment 与稀疏 Item 状态的 `course_enrollments` 和 `course_item_progress`。v13 新增 `course_activity_progress`、`course_capability_attempts`、`course_review_cards`、`course_review_logs`，并仅为 `vocabulary_contexts` 增加四个 stable-key 来源字段。迁移沿用迁移前备份、事务和失败回滚，不重写既有文章、词汇或卡片。

## 已完成

- 英文精读提供首页和学习内容入口，支持网页文章粘贴、正文整理预览、逐句翻译与重点表达、缓存离线阅读、AI 朗读、单词收藏和可选打字；阅读书签保存在既有 settings 表，与打字进度互不覆盖。

- 原有文章库、连续练习、历史统计、错误分析、专项练习、生词本和间隔复习保持兼容。
- 首页和“学习内容”均提供中文五笔入口；文章支持从标题和粘贴正文导入，整篇保存为单一 section，练习接收 Windows IME 提交，按正确汉字计算字/分钟，并与英文 WPM 统计隔离。
- 内置课程可从主窗口浏览 Course、Level、Unit 和 Day，显示动态进度，支持推荐继续、自由进入和已完成 Day 复习。
- “AI 与大模型英语”第一版候选课程已完成 5 个 Level、8 个 Unit、56 个 Day 和 176 条 reviewed 句子；Unit 1–4 与 Unit 5–8 各 88 句，每个 Unit 均具备四天新内容、综合场景、AI 朗读练习和复习自测。
- Unit 1 原 12 条样例保留英文核心语义和 stable key；全课程共有 176 个唯一句子 stable key，没有 deprecated 或 replacement 项。课程与内容版本为 `1.0.0`，状态保持 `reviewed`。
- “全球汽车品牌与车标英语”MVP 已建立 1 个 Level、2 个 Unit、14 个 Day、40 个品牌 stable key 和 40 份本地 SVG。`0.1.1` 将目标改为“品牌名 + 8–12 词简短事实介绍”，练习开始即显示完整英文，车标只作辅助记忆，完成后显示完整中文翻译。课程仍复用现有进度和 schema 13，不创建文章记录。catalog 已提升为 `1.2.1`。
- “币圈与区块链英语”MVP 已建立 1 个 Level、2 个 Unit、14 个 Day 和 40 个唯一 stable key，覆盖钱包、转账、交易、DeFi、TVL、市场指标、跨链和风险英语。`TVL` 明确定义为 `Total Value Locked`；课程活动只有必做打字和可选 FSRS，全部 `audio_hint` 为 `null`，不依赖已移除的朗读或听写能力，不创建文章记录。新增课程后 catalog 提升为 `1.3.0`。
- 课程 Sentence Item 复用现有逐句字符判定与计时；首次输入和完成事件写入 schema 12 兼容状态与 schema 13 typing 活动状态，但课程正文不写文章、文章句子、普通句子尝试或练习记录表。
- 课程 AI 朗读复用现有 MiniMax 音频缓存；用户录音和 Azure 跟读评分不再提供。
- 课程词汇复用共享词条与提取规则，课程来源语境只保存 stable key、版本和字符位置，显示或生成讲解时动态解析正文；一个词条可同时拥有多个文章和课程语境。
- 旧课程句子 FSRS 卡与日志仍按 stable key 保留用于数据兼容，但当前界面不再通过听写页面呈现该队列。共享词条的拼写/词义 FSRS 不受影响。
- enrollment 记录版本低于当前 JSON 语义版本时显示“课程有新内容”、历史版本和当前版本；历史状态不清除，新增 required Item 可按当前内容改变完成率。
- 真实 schema 11 用户库以只读方式通过 SQLite Backup API 生成仓库外副本，仅副本升级到 schema 13；源与目标 integrity 均为 `ok`，全部既有表计数一致，正式用户数据库未修改。
- 跨 AppContext 和 PyInstaller 双启动均验证 enrollment、推荐 Lesson、课程活动、课程 FSRS 和 `in_progress` Item 可恢复；Phase 6A 打包验收基于当时的 12 句内容骨架。Phase 6B 已将同一资源路径扩展为 176 句且未修改打包配置，下一次正式候选构建仍应复核完整内容资源。
- 本机音频设备验收检测到 1 个输入和 5 个输出，短提示音播放及临时录音成功且录音已清理。MiniMax/Azure 凭据均未配置，因此真实云请求明确保留为人工验收项。
- Lesson 完成率按当前 JSON 的 required `(item_stable_key, activity_type)` 动态聚合；typing、speaking、vocabulary 和 review 独立，可选活动不阻止完成，重复练习保留最早完成时间。
- 普通文章可默认进入逐句学习；老数据库升级默认保留连续模式，新安装默认启用逐句模式。
- 首次有效输入开始计时；默认 3 秒无输入自动暂停；句子完成后进入学习计时；Enter 进入下一句但不提前启动有效计时。
- DeepSeek provider、Windows Credential Manager、异步请求、全局缓存、人工编辑、显式重新生成和整篇翻译已接入。
- 文章导入后以完整单段保存，可异步调用 DeepSeek 检查格式、拼写和单词错误；已有文章支持重新检测，建议版本经用户确认后事务化更新并保留历史。逐句文本不再包含首尾空格、Tab 或换行。
- MiniMax 同步 T2A provider、独立凭据、异步生成、参数化缓存、并发去重、退避重试和 QtMultimedia 播放用于单词发音与句子 AI 朗读；连续、逐句和课程练习均保留朗读入口、自动播放与预取。
- Free Dictionary 标准词典、DeepSeek 当前句中文讲解、文章选词收藏、多来源语境、单词/来源句发音、重复打字、原句填空、自评复习和离线缓存已完成第一版。
- 文章导入不再自动拆词或填充候选列表；用户从文章预览、逐句或连续练习原文中主动选词收藏。单词本支持待学习、当前文章已收藏和全部单词范围，并提供右下角快捷入口与添加成功卡片。
- 单词学习使用连续队列，异步词典/讲解只原位刷新右栏，不重载输入状态；完成后自动下一个并显示本轮结果。
- 已完成句子保存 `sentence_attempts`；中途未完成句子按 session 级进度恢复。
- 首页每日学习卡显示有效时间、自动打卡、固定经验档位、连续/累计天数、本周轨迹、长期等级和最近成就。
- 集中式 `LearningTimeTracker` 只接收真实学习行为，使用单调时钟并在 90 秒空闲后截止；网络等待、列表停留和非学习页面不计时，WPM 计时保持独立。
- 首页和单词本的“今日复习”使用 FSRS 6 默认参数与 fuzzing；每个词条独立维护拼写和词义卡，严格保留来源词形大小写。同一词族当天只练一次。services/adaptive_review.py 按需创建 adaptive_word_reviews 表，记录每日题型、跟打进度、提示和难度。提交时在同一事务内保存结果和 FSRS 评分。
- 听写页面、首页/单词本入口、课程听写活动和 listening 复习队列已移除；旧数据库表、旧记录和旧 listening 卡只为数据兼容保留，不再展示或新增。
- AI 朗读：逐句、连续和课程练习共用 MiniMax 语音缓存，支持预取、自动播放、小喇叭播放和 Space 重听；用户录音与 Azure 跟读评分已从当前产品中移除。
- GitHub 源码已推送至 `main`；`v1.0.0-rc1` 和 `v1.0.0` tags 已发布。
- RC Pre-release 和正式 Release 已创建；安装包、便携版、`SHA256SUMS.txt` 和 Release Notes 已上传。
- 发布包已完成 API Key、数据库、日志、录音和个人配置审计。

## 数据目录与隐私

- 正式目录：`%LOCALAPPDATA%\EnglishStudio\`；首次运行会兼容复制旧 `EnglishTypingTrainer` 数据并保留旧目录。
- 开发/验收：`ENGLISH_TYPING_TRAINER_DATA_DIR` 指向独立目录。
- Mac 正式目录：`~/Library/Application Support/EnglishStudio/`；不迁移或修改 Windows 数据。
- API Key：Windows Credential Manager / macOS 原生钥匙串；业务测试使用内存凭据存储，Mac 构建机另以随机服务名测试真实钥匙串并清理。
- 翻译缓存：用户本地 SQLite；日志不记录 Key 或大段正文。

## 测试状态

2026-12-12，拾句 2.5.1 的 Windows 全量测试为 415 项通过、1 项跳过（原生 macOS 钥匙串）。使用独立字节码缓存复跑，结果一致。

- 深浅主题离屏检查覆盖默认窗口和 1280×720。最小窗口逐一打开三门课程的 84 个课次，检查标题宽度、学习按钮和返回后的阶段与单元。
- 2.5.0 在隔离库写入的课程进度可由 2.5.1 读回。Windows 便携 ZIP 解压后核对 349 个文件，隔离库连续两次启动及完整性、外键检查通过。截图与验收结果见本机 `artifacts/Shiju-2.5.1/`。

2026-12-12，拾句 2.5.0 的 Windows 全量测试为 411 项通过、1 项跳过。升级前为 369 项通过、1 项跳过。跳过项需要原生 macOS 钥匙串。Python 3.14.6，PySide6 6.11.1，SQLite schema 13。

- 在隔离库使用 SQLite 语句跟踪，AI 课程 208 项必修内容的单次课程总进度查询从 384 条降到 2 条。计时器未到写入周期时，连续调用 50 次普通打字活动处理函数没有触发 SQL。该测量只覆盖活动计时，不包含首次输入的翻译预取和练习存档。
- 三门课程、12 个单元、256 句通过结构校验。AI 课程 176 句通过内容 QA，覆盖 53 个必需词汇与 10 个句型。
- 首页深浅色离屏检查覆盖 1280×720、1440×940 和 1920×1080。模拟数据验证精读、中文打字、课程和单词复习入口。整篇翻译使用模拟响应检查去重、失败恢复、取消和续传。
- 便携 ZIP 解压后核对 344 个文件，验证所需资源并排查数据库、日志和源码混入。解压版和源码启动脚本均在隔离目录连续启动两次，首次写入课程进度，再次读取成功。数据库完整性和外键检查通过。
- 本轮未验证真实付费 API、音频设备、实体中文输入法、Windows 安装器或原生 Mac。便携测试包未签名。验收文件保存在本机 `artifacts/Shiju-2.5.0/`。

2026-11-07，随手词典 2.4.0：全量 369 passed、1 skipped（原生 Mac 钥匙串）；新增 13 项回归，未移除旧测试。隔离数据目录的可见窗口深浅主题、小卡片切换、置顶与返回烟测通过；正式数据库哈希保持不变。真实付费 API、实际音频及 Mac 本功能实机验收未完成。说明与证据见 [随手词典](docs/dictionary-card.md)。

2026-11-02，Mac 适配的 Windows 回归：356 passed、1 skipped（原生 Mac 钥匙串测试）；Python 3.14.6。保留原 342 项测试，新增 15 项 Mac 路径、凭据、快捷键、证书与包审计回归，共 357 项。独立目录启动通过，正式数据库前后 SHA-256 均为 13b87a591ef5f92d9eeadf927f13add78be33afc9b2d3594ce3712e93b6f8428。原生 macOS 15.8.2 arm64 构建机全量 357 passed（含真实钥匙串测试），打包版双启动持久化和 HTTPS 验证通过，已生成 DMG 和 ZIP。详见 [Mac 测试版交付报告](docs/macos-delivery-2.3.0.md)。用户 Mac 27.2 的音频、输入法、Finder/Dock 和安装体验未验证。

2026-11-02，品牌同步专项：UI、数据备份和版本配置回归 13 passed；隔离可见窗口深浅主题烟测通过，正式数据库前后 SHA-256 一致。应用版本保持 2.2.0，本轮未重新构建安装包。

同日图标同步：新书页与引号图标接入窗口、侧栏和打包配置，UI 与版本配置回归 10 passed；PNG、七档尺寸 ICO 与 ICNS 的 Qt 解码验证通过，隔离窗口烟测与正式数据库哈希检查通过。Mac 图标仅为资源预备，真实 Dock 与安装包构建尚未验证。

2026-10-08：全量 pytest 为 342 passed。在原有 327 项基础上新增 15 项英文精读回归，覆盖正文整理、预览确认、内容去重、阅读书签与打字进度隔离、重启恢复、异步回调、失败重试、缓存零请求、真实 Qt 后台线程、单词收藏和三个尺寸的深浅主题。可见窗口自动烟测使用独立目录和离线示例缓存，schema 保持 13，正式数据库前后 SHA-256 一致。真实 DeepSeek/MiniMax 联调与真人阅读体验仍由用户验证。测试数量以实际 pytest 输出为准。

## 尚未完成

- 阶段 B 已完成真实 Free Dictionary、DeepSeek 三语境讲解、词典音频、MiniMax 单词回退和来源句缓存联调；隔离数据目录中二次运行未重复调用 DeepSeek/MiniMax。
- 真实 MiniMax 课程短句生成、缓存命中和内容版本换键受本机缺少凭据限制，仍需按发布加固清单完成 1–2 次短请求。
- 安装器中文向导资源仍待补充；当前安装向导为英文，应用本体为中文。
- 完整安装、覆盖安装、卸载和重装真人矩阵仍需在实际使用中持续验证。
- 实际使用中的 Bug 收集与 v2.0.x 维护仍在进行。
- 真人逐句输入验收；mock provider 运行验收不能替代真人输入。
- 排行榜、社交分享、商店、虚拟货币、装扮和复杂任务不在当前范围。
- Phase 6B 候选内容已完成；仍需目标用户逐日试学、英语内容审核者签核、Unit 6–8 技术复核，以及真实 Provider 的短音频人工验收。未完成这些门禁前不得把课程状态提升为 `published`。
- 车标课程仍需逐品牌核对简短介绍事实、当前官方视觉、商标/品牌指南与目标市场使用边界，并由真人试学确认内容长度、品牌读音和严格大小写是否合理；完成前保持 `draft`。
