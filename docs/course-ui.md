# 课程浏览与打字学习

## 2.5.1 的课程目录

从“学习内容 → 内置课程”进入 `CoursePage`。课程 JSON 保存正文和层级。SQLite schema 13 保存学习记录，浏览目录与搜索不会创建选课记录。

- 左栏按课程名称、副标题和主题搜索，显示预计天数、状态及进度。初次加载优先选中最近学习的活跃课程，刷新时尽量保留当前选择。单门课程加载失败时仍可使用其他课程。右上角的刷新图标可以重新读取课程资源。
- 右栏标题旁的“课程介绍”提供学习目标与总进度。阶段下拉框切换单元列表，单元标题展开或收起每日任务。进入课程时自动展开推荐课次所在单元。切换到其他阶段或收起当前单元后，可使用“定位当前课”返回。
- 蓝色按钮在对应课次直接开始或继续学习，已完成的课次可以直接复习。单击课名可查看目标、句子、活动状态及适用的朗读和词汇入口。返回时定位刚查看的课次。跨单元跳学只显示提示，不会自动完成之前的内容。

目录使用 `CourseProgressService.get_lesson_states()` 批量读取活动状态。切换阶段复用同一份数据。不同课次可能复用句子，只有 `get_next_lesson()` 推荐的课次获得蓝色标记。暂停或归档的课程仍可手动浏览与进入。课程能力与数据库设计见 [课程能力](course-capabilities.md)。

## 课程学习会话

`AppContext.course_learning_service` 提供 `CourseLearningService`。它通过课程和 Day ID 构造内存中的 `CourseLearningSession`，主要字段包括：

```text
course_id / course_stable_key
unit_id
lesson_id / lesson_stable_key
sentence_ids / item_stable_keys
current_index
session_mode: recommended | manual | review
```

服务按 Lesson 的新句、复习句和 activity 引用顺序去重，忽略 deprecated Item，并把 `CourseSentence` 适配为现有逐句组件需要的内存 `ArticleSentence`。适配对象没有文章句子 ID，使用连续内存 offset；课程对象本身保持冻结且不被修改。

推荐和继续模式跳过已经完成的 Item；如果 Day 已全部完成，则自动进入 review 模式并重新提供全部有效句子。review 模式不会清除原完成时间或降低历史状态。课程内容在学习过程中刷新并导致 stable key 或引用失效时，会在当前练习状态区提示，并记录课程 ID、稳定键和原因。

## 复用现有打字能力

课程学习直接调用 `SentencePracticeView`、`SentenceLearningSession` 和 `TypingSession`，因此字符级正确性、大小写设置、退格、暂停、有效输入计时和统计继续使用现有实现，没有第二套字符判定逻辑。

课程模式只增加薄适配：

- 中文区显示课程 JSON 已提供的译文，不调用 AI 翻译，也不写翻译缓存；
- 课程模式关闭文章级翻译与人工编辑，保留单词收藏。
- Phase 5 已通过 stable key、内容版本和音频参数建立课程跟读标准音频缓存键，课程缓存的正文预览为空；
- 学习事件使用 `course_` 前缀，且不附带文章或文章句子 ID，以区分课程来源；
- 不生成临时文章，不调用文章编辑、删除或分段服务。

## 状态写入时机

- 第一次有效字符输入：`start_item()`，状态变为 `in_progress`，同一会话对同一 Item 只调用一次。
- 一次完整输入句子：`complete_item()`，状态变为 `completed`。
- 退出未完成句子：已经写入的 `in_progress` 保留；下次继续仍从这个未完成 Item 开始。
- 重练已完成句子：保留最早完成时间和完成状态，仅按状态服务既有规则更新实际练习信息。
- Day、Unit 和 Course 完成率：每次展示时由当前 JSON 的有效必做 Item 动态聚合，不另建进度行。

`skipped` 在 UI 中显示“暂时跳过”，不显示为完成。Phase 6A 会比较 enrollment 最后学习版本和当前课程语义版本；版本提高时显示“课程有新内容”、记录版本与当前版本，并定位当前推荐 Day。历史状态仍按 stable key 保留，完成率按当前 required 活动动态重算。schema 13 不保存长期版本时间线，因此用户开始学习新版本后，enrollment 会记录当前版本。

## 错误与重新加载

课程页分别处理 catalog 整体异常、单门课程隔离失败、缺失 Day、断裂引用、空 Day 和进度数据库异常。日志只记录课程 ID、stable key、资源路径或异常原因，不记录课程全文和用户输入全文。课程页的“重新加载”调用 `CourseRepository.reload()`；测试可通过：

```python
context = build_app_context(
    data_dir=temp_data,
    courses_root=temp_courses,
)
```

注入临时课程目录，覆盖损坏课程、缺失 catalog 与内容刷新场景。

## 为什么不写文章表

内置课程是版本化、只读的发布资源，文章则是用户可编辑、可删除的持久内容。把课程句子伪装成文章会引入两套身份、升级同步、删除语义和全文复制问题。因此课程学习只把正文放入当前进程的打字会话，持久化只使用 stable key 关联 schema 12 状态；`articles`、`article_sections`、`article_sentences`、`sentence_attempts` 和普通 `practice_sessions` 都不会收到课程正文或课程学习记录。

## 当前边界

Phase 4 的基础打字设计不创建普通文章或练习记录。Phase 5 已在 `CourseLearningSession.item_stable_keys` 之上完成显式能力适配，Phase 6A 已补齐课程到期复习、版本提示和真实环境加固。当前仍不实现 schema 14、课程编辑、在线更新、强制解锁或完整内容；详见 `docs/course-capabilities.md` 与 `docs/course-release-hardening.md`。
