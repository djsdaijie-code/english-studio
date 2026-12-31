"""Local Chinese-to-English practice. Never score against typing or FSRS."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import re

from .lexicon import lemma, local_phrases
from .study_words import resolve_meaning

LEVELS = ("未练习", "需要帮助", "基本掌握", "独立完成", "熟练掌握")
FLUENT_DAYS = 3
HINT_NAMES = {"word": "词语", "pattern": "句型", "listen": "听原句", "answer": "看原句",
              "clue": "纠错", "switch": "切换看原文"}
_TOKEN = re.compile(r"\d+(?:\.\d+)+|[\w]+(?:['’\-][\w]+)*|[^\s.,!?，。！？]", re.UNICODE)
_VERBS = {"closes": "close", "runs": "run", "saves": "save", "works": "work",
          "opens": "open", "freezes": "freeze", "crashes": "crash", "starts": "start",
          "stops": "stop", "loads": "load", "fails": "fail", "needs": "need"}


@dataclass(frozen=True)
class Comparison:
    kind: str
    title: str
    explanation: str
    mistake: tuple[int, int] | None = None
    # Boundary between clauses in the student's text and reference, respectively.
    split: tuple[int, int] | None = None
    solution: str = ""

    @property
    def accepted(self):
        return self.kind in ("match", "reordered", "alternative")


def tokens(text):
    return tuple(m[0].casefold().replace("’", "'") for m in _TOKEN.finditer(text))


def _clauses(text):
    # Only swap intact adverbial clauses. Don't reorder individual words or
    # treat indirect questions such as "I wonder when ..." as adverbials.
    match = re.fullmatch(r"((?:when|if|because)\s+[^,]+),\s*(.+)", text, re.I)
    if not match:
        match = re.fullmatch(r"(.+?),?\s+((?:when|if|because)\s+.+)", text, re.I)
        if not match or re.search(r"\b(ask|tell|say|know|wonder|remember|check|see|show|decide|find)\w*\b",
                                  match[1], re.I):
            return
    first, second = map(tokens, match.groups())
    if min(len(first), len(second)) >= 2 and sum(t in ("if", "because", "when") for t in first+second) == 1:
        return second+first, len(second), match.start(2)


def compare(answer: str, reference: str, alternatives=(), mistakes=()) -> Comparison:
    given, expected = tokens(answer), tokens(reference)
    if given and given == expected:
        return Comparison("match", "和原句一致", "用词和语序一致。再听一遍，留意自然的停顿。")
    options = [expected]
    matches = list(_TOKEN.finditer(answer))
    if clauses := _clauses(reference):
        swapped, boundary, original = clauses
        if given == swapped:
            comment = "你先说条件，原句先说结果。两种语序都自然。"
            if given[0] == "because":
                comment = "你先说原因，原句先说结果。两种语序都自然。"
            elif given[0] == "when":
                comment = "你先说什么时候发生，原句先说发生了什么。两种语序都自然。"
            elif expected[0] in ("when", "because", "if"):
                comment = "你把主句放在前面，原句把从句放在前面。两种语序都自然。"
            return Comparison("reordered", "换个语序也可以", comment,
                              split=(matches[boundary].start(), original))
        options.append(swapped)
    if given and any(given == tokens(alt) for alt in alternatives if alt):
        return Comparison("alternative", "换个说法也可以", "你用了课程收录的另一种表达，可以对照两句的用词。")
    for form in options:
        if len(given) != len(form):
            continue
        different = [i for i, pair in enumerate(zip(given, form)) if pair[0] != pair[1]]
        if len(different) == 1:
            i = different[0]
            if i and _VERBS.get(form[i]) == given[i]:
                subject = form[i-1]
                if i >= 2 and form[i-2] in ("my", "the", "this", "a", "your") and subject in (
                        "app", "system", "program", "file", "window", "page", "computer", "screen", "server"):
                    subject = " ".join(form[i-2:i])
                elif subject not in ("it", "he", "she"):
                    continue
                return Comparison("correct", "再看看动词结尾",
                                  f"{subject} 是单数。描述经常发生的事时，动词的结尾要怎么变？",
                                  mistake=matches[i].span(),
                                  solution=f"{subject} 是第三人称单数，描述反复发生的事时，{given[i]} 要写成 {form[i]}。")
    for error in mistakes:
        if given != tokens(error.incorrect) or not matches:
            continue
        left = 0
        while left < min(len(given), len(expected)) and given[left] == expected[left]:
            left += 1
        right, end = len(given), len(expected)
        while min(right, end) > left and given[right-1] == expected[end-1]:
            right -= 1
            end -= 1
        if max(right-left, end-left) <= 2:
            if right == left:
                # Point to the adjacent word, never underline the whole answer.
                left = min(left, len(matches)-1)
                right = left+1
                clue = "看看标记的词前后，是不是少了点什么？"
            else:
                clue = "想一想这里的搭配和用词，再试一次。"
            return Comparison("correct", "检查这处表达", clue,
                              (matches[left].start(), matches[right-1].end()), solution=error.explanation_zh)
    return Comparison("unknown", "请自行对照", "这可能是另一种说法。暂不能确定是否等义，本次只记录尝试。")


@dataclass(frozen=True)
class Hint:
    start: int
    chinese: str
    word: str
    offset: int
    source: str
    clue: str


_ALIASES = {
    "app": "应用程序 应用 软件", "click": "点击 单击 点", "close": "关闭 关了 关掉 关",
    "freeze": "卡住 卡死", "open": "打开 开启", "start": "开始 启动 新建", "new": "新的 新",
    "chat": "对话 聊天", "create": "创建 新建", "prompt": "提示词 提示", "message": "消息 信息",
    "try": "尝试 试试", "use": "使用", "write": "编写 写", "edit": "编辑 修改", "test": "测试",
    "export": "导出", "error": "错误 报错", "issue": "问题", "search": "搜索 查找", "log": "日志",
    "send": "发送 发给", "translate": "翻译", "english": "英语 英文", "simple": "简单 易懂",
    "change": "改动 更改 改变 修改", "restart": "重启 重新启动", "copy": "复制", "read": "阅读 读取",
    "folder": "文件夹", "name": "名称 名字", "upload": "上传", "download": "下载",
    "default": "默认", "settings": "设置", "original": "原始 原", "answer": "回答 答案",
    "question": "问题", "word": "单词 词语", "sentence": "句子 这句",
    "stop": "停止", "type": "输入", "response": "回答 回复", "request": "请求", "again": "再次 重新",
    "ready": "准备好", "result": "结果", "task": "任务", "work": "工作", "context": "上下文 背景",
    "example": "例子 示例", "document": "文档", "step": "步骤", "share": "分享 共享",
    "compare": "比较 对比", "select": "选择", "choose": "选择", "remove": "移除 删除",
    "wallet": "钱包", "transaction": "交易", "address": "地址", "balance": "余额", "network": "网络",
    "deposit": "充值 存款", "withdrawal": "提现 提款", "fee": "手续费 费用", "order": "订单 委托",
    "price": "价格", "risk": "风险", "maintenance": "维护", "token": "代币", "transfer": "转账 转移",
    "confirm": "确认", "trading": "交易", "market": "市场", "account": "账户 账号",
    "car": "汽车 车", "brand": "品牌", "logo": "车标 标志", "sedan": "轿车", "model": "模型 车型 车款",
    "hatchback": "掀背车 两厢车", "label": "展签 标签", "letter": "字母", "vehicle": "车辆 汽车",
    "electric": "电动", "hybrid": "混动 混合动力", "engine": "发动机", "wheel": "车轮",
    "right": "右侧 右边", "left": "左侧 左边", "front": "前部 车头 前面", "rear": "车尾 后部",
}
_CHUNKS = {"in progress": "进行中", "new chat": "新对话", "log file": "日志文件",
           "click Save": "点击保存", "try again": "重试", "at the same time": "同时",
           "trading pair": "交易对", "in simple English": "用简单的英语",
           "body style": "车身形式", "model year": "年款", "last letter": "最后一个字母"}


def hints(text, chinese, core=(), glosses=()):
    candidates = []
    for m in re.finditer(r"[A-Za-z]+(?:['’-][a-zA-Z]+)*", text):
        form = m[0].lower()
        base = _VERBS.get(form, lemma(form))
        if form.endswith("s") and form[:-1] in _ALIASES:
            base = form[:-1]
        clue = ""
        if form in _VERBS:
            clue = "这里用动词原形提示，想想主语和动词的结尾。"
        elif form != base:
            clue = "提示的是原形，写的时候注意词形。"
        elif m[0][0].isupper() and m.start() > 0:
            clue = "注意这里的首字母大写。"
        means = _ALIASES.get(base, "").split() + re.split("[，；（]", resolve_meaning(form, text, chinese))
        for zh in means:
            if zh and zh in chinese and (len(zh) > 1 or zh in _ALIASES.get(base, "").split()):
                candidates.append(Hint(chinese.index(zh), zh, base if form != base else m[0],
                                       m.start(), m[0], clue))
    for phrase, zh in [*local_phrases(text, chinese, core), *_CHUNKS.items(), *glosses]:
        match = re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text, re.I)
        if zh and zh in chinese and match and phrase and tokens(phrase) != tokens(text):
            candidates.append(Hint(chinese.index(zh), zh, match[0], match.start(), match[0],
                                   "这几个词放在一起用。" if " " in phrase else ""))
    result, used = [], set()
    for hint in sorted(candidates, key=lambda h: -len(h.chinese)):
        span = set(range(hint.start, hint.start+len(hint.chinese)))
        if used.isdisjoint(span):
            result.append(hint)
            used.update(span)
    return sorted(result, key=lambda h: h.start)


def structure(reference):
    text = reference.lower()
    for word in ("when", "if", "because"):
        if text.startswith(word+" "):
            return word.title()+" ___ , ___ ."
        if f" {word} " in text:
            return "___ "+word+" ___ ."
    if text.strip().endswith("?"):
        return "疑问词或助动词 + ___ + ___ ?"
    if re.match(r"(start|send|open|click|edit|use|show|check|please|try|explain|write|create)\b", text):
        return "动词原形 + ___"
    if m := re.search(r"\b(should|can|will|must|could|would)\b", text):
        return "___ "+m[0]+" + 动词原形 + ___"
    return "先想谁做了什么，再补充细节。  ___ + ___"


@dataclass(frozen=True)
class Record:
    level: int
    attempts: int
    days: int
    hints: dict[str, int]
    queued: bool
    aid: int

    @property
    def label(self):
        if not self.level and self.attempts:
            return "待对照"
        return LEVELS[self.level]


class WritingStore:
    """Append-only attempts and hint log. A revealed comparison also aids a retry."""
    def __init__(self, database, now=datetime.now):
        self.db = database
        self.now = now
        with database.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS sentence_writing_events(
                id INTEGER PRIMARY KEY, item TEXT NOT NULL, at TEXT NOT NULL,
                kind TEXT NOT NULL, detail TEXT NOT NULL, grade INTEGER NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS writing_events_item ON sentence_writing_events(item,id)")
            db.execute("CREATE TABLE IF NOT EXISTS sentence_writing_queue(item TEXT PRIMARY KEY)")

    def toggle(self, key):
        with self.db.transaction() as db:
            if not db.execute("DELETE FROM sentence_writing_queue WHERE item=?", (key,)).rowcount:
                db.execute("INSERT INTO sentence_writing_queue VALUES (?)", (key,))

    def record(self, key):
        db = self.db.connect()
        now = self.now()
        hits, days = {}, set()
        attempts = aid = best = 0
        latest = ""
        for at, kind, grade in db.execute(
                "SELECT at,kind,grade FROM sentence_writing_events WHERE item=? ORDER BY id", (key,)):
            today = at[:10] == now.date().isoformat() or datetime.fromisoformat(at) > now-timedelta(minutes=15)
            if kind in HINT_NAMES:
                hits[kind] = hits.get(kind, 0)+1
                if today:
                    aid = max(aid, 2 if kind in ("answer", "switch") else 1)
            else:
                attempts += 1
                if grade:
                    best = max(best if latest == at[:10] else 0, grade)
                    latest = at[:10]
                if grade == 3:
                    days.add(at[:10])
                if today:
                    aid = max(aid, 1 if kind == "correct" else 2)
        queued = bool(db.execute("SELECT 1 FROM sentence_writing_queue WHERE item=?", (key,)).fetchone())
        return Record(4 if best == 3 and len(days) >= FLUENT_DAYS else best, attempts, len(days), hits, queued, aid)

    def hint(self, key, kind, detail=""):
        if kind not in HINT_NAMES:
            raise ValueError(kind)
        self._append(key, kind, detail, 0)

    def submit(self, key, answer, result, draft_aid=0):
        aid = max(self.record(key).aid, draft_aid)
        grade = 3-aid if result.accepted else 0
        self._append(key, result.kind, answer, grade)
        if result.mistake:
            self.hint(key, "clue")
        return grade

    def _append(self, key, kind, detail, grade):
        with self.db.transaction() as db:
            db.execute("""INSERT INTO sentence_writing_events(item,at,kind,detail,grade)
                          VALUES(?,?,?,?,?)""", (key, self.now().isoformat(), kind, detail, grade))
