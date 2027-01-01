"""Local word hints for completed typing exercises. No per-word remote requests."""
from __future__ import annotations

import re
from dataclasses import dataclass
from english_typing_trainer.database.sense_reviews import prepare_senses

from english_typing_trainer.services.context_gloss import sentence_gloss, clean_meaning
from english_typing_trainer.services.lexicon import PHRASES, family, lemma


# Short technical senses for the built-in practice topics. Prefer the supplied
# translation and word-level course/dictionary hints over these defaults.
_HINTS = {
    "reproduce": "复现", "reproduced": "复现", "untouched": "未改动的", "original": "原始的",
    "freeze": "卡住", "freezes": "卡住", "frozen": "卡住的", "crash": "崩溃", "crashes": "崩溃",
    "prompt": "提示词", "response": "回复", "draft": "草稿", "upload": "上传", "download": "下载",
    "attach": "附上", "attachment": "附件", "automatically": "自动地", "summarize": "总结",
    "summary": "摘要", "confirm": "确认", "confirmation": "确认", "permission": "权限",
    "permissionless": "无需许可", "modify": "修改", "replace": "替换", "duplicate": "副本",
    "vocabulary": "词汇", "translate": "翻译", "translation": "译文", "conversation": "对话",
    "assistant": "助手", "request": "请求", "instruction": "指令", "context": "上下文",
    "preview": "预览", "export": "导出", "import": "导入", "backup": "备份", "restore": "恢复",
    "debug": "调试", "diagnose": "诊断", "inspect": "检查", "verify": "核实", "expected": "预期的",
    "actual": "实际的", "occasionally": "偶尔", "intermittent": "间歇的", "unexpected": "意外的",
    "temporarily": "暂时", "available": "可用的", "invalid": "无效的", "missing": "缺失的",
    "directory": "目录", "folder": "文件夹", "terminal": "终端", "command": "命令",
    "configuration": "配置", "feature": "功能", "requirement": "要求", "repository": "代码仓库",
    "environment": "环境", "dependency": "依赖项", "browser": "浏览器", "extension": "扩展",
    "application": "应用程序", "database": "数据库", "interface": "界面", "network": "网络",
    "connection": "连接", "timeout": "超时", "retry": "重试", "restart": "重启", "rollback": "回滚",
    "fix": "修复", "issue": "问题", "error": "错误", "report": "报告", "message": "消息",
    "encrypt": "加密", "wallet": "钱包", "transaction": "交易", "blockchain": "区块链",
    "liquidity": "流动性", "slippage": "滑点", "balance": "余额", "exchange": "交易所",
    "vehicle": "车辆", "manufacturer": "制造商", "automaker": "汽车厂商", "brand": "品牌",
    "electric": "电动的", "hybrid": "混合动力", "luxury": "豪华的", "engine": "发动机",
    "immediately": "立即", "instead": "改为", "separate": "单独的", "accurate": "准确的",
    "polite": "礼貌的", "detail": "细节", "specific": "具体的", "clearly": "清楚地",
}
_BASIC = {
    "respond": "响应", "printer": "打印机", "work": "工作", "again": "再次", "here": "这里",
    "ready": "准备好的", "stop": "停止", "generate": "生成", "log": "日志", "file": "文件", "click": "点击", "save": "保存", "change": "更改", "edit": "编辑",
    "app": "应用", "sometimes": "有时", "line": "行", "test": "测试", "open": "打开",
    "try": "尝试", "start": "开始", "copy": "复制", "chat": "聊天", "send": "发送",
    "delete": "删除", "type": "输入", "check": "检查", "new": "新的", "note": "笔记",
}
_WORD = re.compile(r"[a-zA-Z]+(?:['’\-][a-zA-Z]+)*")


def is_known_word(key):
    return key in _HINTS or key in _BASIC


@dataclass
class StudyWord:
    text: str
    start: int
    end: int
    label: str
    meaning: str = ""
    saved: bool = False
    highlight: bool = False
    mastered: bool = False
    here: bool = False
    context_id: int | None = None


def _short(value: str) -> str:
    for part in re.split(r"[；;，,、。/\n（(]", value or ""):
        part = part.strip()
        if re.search("[一-龥]", part) and len(part) <= 10:
            return part
    return ""


def annotated_meaning(word, expressions):
    key = word.casefold().replace("’", "'")
    for item in expressions:
        if not isinstance(item, dict):
            continue
        expression, meaning = item.get("expression"), item.get("meaning")
        if (isinstance(expression, str) and isinstance(meaning, str)
                and expression.strip().casefold().replace("’", "'") == key
                and (value := clean_meaning(meaning, word))):
            return value
    return ""


def resolve_meaning(word, sentence="", translation="", *, stored="", pos="", expressions=()):
    """Prefer this source's saved sense, then its exact bilingual annotations."""
    if existing := clean_meaning(stored, word) or annotated_meaning(word, expressions):
        return existing
    key = word.casefold().replace("’", "'")
    base = lemma(key)
    return (sentence_gloss(key, sentence, translation, pos)
            or PHRASES.get(base) or _HINTS.get(key) or _HINTS.get(base) or _BASIC.get(base, ""))


def saved_terms(database, keys, book="", *, sentence="", source_key="", sense_for=None):
    lookup = sorted({form for key in keys for form in family(key)})
    saved = {}
    if database:
        prepare_senses(database.connect())
        for pos in range(0, len(lookup), 400):
            params = lookup[pos:pos + 400]
            marks = ",".join("?" for _ in params)
            rows = database.connect().execute(f"""
                SELECT e.normalized_word, CASE WHEN m.mastered=1 THEN 'mastered'
                       WHEN m.mastered=0 AND s.status='mastered' THEN 'learning' ELSE s.status END,
                       c.contextual_meaning_zh, c.course_stable_key, c.article_id,
                       c.item_stable_key, c.source_sentence, c.id
                FROM vocabulary_entries e JOIN vocabulary_learning_state s ON s.vocabulary_entry_id=e.id
                LEFT JOIN vocabulary_contexts c ON c.vocabulary_entry_id=e.id
                LEFT JOIN word_sense_marks m ON m.context_id=c.id
                WHERE e.normalized_word IN ({marks}) ORDER BY c.is_manual DESC, c.updated_at DESC, c.id DESC
            """, params)
            for word, status, meaning, course, article, item, source, cid in rows:
                key = lemma(word)
                if sense_for and cid in sense_for:
                    current = sense_for[cid]
                    status = "mastered" if current.mastered else "learning"
                    if sentence:
                        meaning = next(s.meaning for s in current.sources if s.context_id == cid)
                here = not book or (course and book == "course:" + course) or book == f"article:{article}"
                # The same book can contain two different uses of the word.
                matched = item == source_key if item else " ".join((source or "").split()) == " ".join(sentence.split())
                if sentence and (not here or not matched):
                    saved.setdefault(key, ("", "", False, None))
                    continue
                old, gloss, present, previous = saved.get(key, (status, "", False, None))
                if sentence and not present:
                    old = status
                sense = clean_meaning(meaning, word) if sentence else meaning
                if not gloss and sense:
                    gloss = _short(sense) or sense
                    previous = cid
                saved[key] = (status if old == "mastered" else old, gloss, bool(present or here), previous or cid)
    return saved


def inline_meaning(word, text, translation="", expressions=(), stored=""):
    """A single-word annotation never borrows the translation of the entire phrase."""
    sense = resolve_meaning(word, text, translation, stored=stored, expressions=expressions)
    if sense:
        return _short(sense) or sense
    key = lemma(word)
    if key == "in" and re.search(r"\bin (?:simple |plain )?english\b", text, re.I):
        return "用"
    if key == "not":
        return "没有" if "没有" in translation else "不"
    if key == "the":
        return "这（特指）"
    if "right away" in text.casefold() and key in ("right", "away"):
        return "立刻" if key == "right" else "与 right 连用"
    if "look up" in text.casefold() and ("查" in translation or "搜索" in translation):
        if key in ("look", "up"):
            return "查找" if key == "look" else "与 look 连用"
    if key in ("is", "are", "am", "was", "were") and re.search(
            rf"\b{key} (?:not )?[a-z]+ing\b", text, re.I):
        return "表示进行"
    if key == "leave" and "untouched" in text.casefold():
        return "让…保持"
    return {
        "i": "我", "you": "你", "we": "我们", "he": "他", "she": "她", "it": "它",
        "they": "他们", "my": "我的", "your": "你的", "me": "我", "this": "这个", "that": "那个",
        "when": "当…时", "if": "如果", "please": "请", "and": "和", "or": "或者", "but": "但是",
        "a": "一个", "an": "一个", "is": "是", "are": "是", "can": "能", "must": "必须",
        "use": "使用", "learn": "学习", "word": "单词", "sentence": "句子", "write": "写",
        "read": "读", "load": "加载", "create": "创建", "car": "汽车", "help": "帮助",
        "simple": "简单的", "english": "英语", "plain": "通俗的",
        "look": "看", "up": "向上", "care": "照料", "possible": "可能的",
        "mistake": "错误", "example": "例子", "sure": "确定的", "step": "步骤",
        "quit": "退出", "close": "关闭", "closes": "关闭", "should": "应该",
        "find": "找到", "show": "显示", "before": "在…之前", "after": "在…之后",
    }.get(key, "")


def study_words(text, database=None, *, paragraph=False, core=(), expressions=(), translation="", book="", source_key="", sense_for=None):
    words = []
    for chunk in re.finditer(r"\S+", text):
        matches = list(_WORD.finditer(text, chunk.start(), chunk.end()))
        if not matches:
            words.append(StudyWord("", chunk.start(), chunk.end(), chunk.group()))
            continue
        for index, match in enumerate(matches):
            start = match.start() if index else chunk.start()
            end = matches[index + 1].start() if index + 1 < len(matches) else chunk.end()
            words.append(StudyWord(match.group(), match.start(), match.end(), text[start:end]))
    keys = {w.text.lower().replace("’", "'") for w in words if w.text}
    saved = saved_terms(database, keys, book, sentence="" if paragraph else text,
                        source_key=source_key, sense_for=sense_for)
    important = {part.lower() for phrase in core for part in _WORD.findall(phrase)}
    hints = {entry.get("expression", "").lower(): _short(entry.get("meaning", "")) for entry in expressions}
    ranked = {}
    for word in words:
        if not word.text:
            continue
        key = word.text.lower().replace("’", "'")
        candidates = (key, lemma(key))
        word.saved = lemma(key) in saved
        if paragraph and not word.saved:
            continue
        status, known, word.here, word.context_id = saved.get(lemma(key), ("", "", False, None))
        word.mastered = status == "mastered"
        if word.mastered:
            continue
        local = next((_HINTS[k] for k in candidates if k in _HINTS), "")
        basic = next((_BASIC[k] for k in candidates if k in _BASIC), "")
        relevant = local and (local in translation or local.rstrip("的") in translation)
        contextual = sentence_gloss(key, text, translation)
        if key == "untouched" and ("原样" in translation or "不动" in translation):
            contextual, relevant = "未改动的", True
        word.meaning = hints.get(key) or (local if relevant else known)
        if contextual and (word.saved or relevant or (key in important and (local or not basic))) and not hints.get(key):
            word.meaning = contextual
        if word.saved or key in important or relevant or (local and not paragraph and not translation):
            word.meaning = word.meaning or local or (basic if word.saved else "")
        if word.saved or word.meaning:
            ranked[key] = (word.saved, bool(hints.get(key)), key in important, len(key))
    selected = set(ranked if paragraph else sorted(ranked, key=ranked.get, reverse=True)[:3])
    for word in words:
        word.highlight = word.text.lower().replace("’", "'") in selected
        if not paragraph and word.here and not word.mastered:
            word.highlight = True
            known = saved[lemma(word.text)][1]
            word.meaning = inline_meaning(word.text, text, translation, expressions, known)
            continue
        if not word.highlight:
            word.meaning = ""
        if not paragraph and not word.meaning and not word.mastered:
            key = lemma(word.text)
            word.meaning = hints.get(word.text.lower()) or sentence_gloss(key, text, translation) or _BASIC.get(key, "")
            if key == "closes" and "关" in translation:
                word.meaning = "关闭"
    return words
