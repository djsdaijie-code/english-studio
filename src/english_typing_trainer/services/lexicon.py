"""Conservative spelling families. Never stem unknown words such as news or business."""
import re

FORMS = {}
FAMILIES = {}
for group in (
    "respond responds responding responded", "freeze freezes freezing froze frozen",
    "save saves saving saved", "reproduce reproduces reproducing reproduced",
    "change changes changed changing", "file files", "app apps", "issue issues",
    "click clicks clicked clicking", "work works working worked", "run runs running ran",
    "go goes going went gone", "leave leaves leaving", "stop stops stopped stopping",
    "try tries trying tried", "check checks checking checked", "error errors",
    "message messages", "prompt prompts prompted prompting", "sentence sentences",
    "request requests requested requesting", "word words", "open opens opening opened",
    "send sends sending sent", "copy copies copying copied", "use uses using used",
    "edit edits editing edited", "test tests testing tested", "line lines",
    "folder folders", "upload uploads uploaded uploading", "download downloads downloaded downloading",
    "restart restarts restarted restarting", "translate translates translated translating",
    "look looks looked looking", "learn learns learned learning learnt",
    "make makes making made", "write writes wrote written writing",
    "load loads loading loaded", "read reads reading", "create creates creating created",
    "drive drives driving drove driven", "car cars", "vehicle vehicles", "brand brands",
    "wallet wallets", "transaction transactions", "permission permissions", "backup backups",
):
    forms = group.split()
    FAMILIES[forms[0]] = forms
    FORMS.update(dict.fromkeys(forms, forms[0]))


def lemma(word):
    key = word.casefold().replace("’", "'")
    return FORMS.get(key, key)


def family(word):
    key = lemma(word)
    return FAMILIES.get(key, [key])


def form_note(word, translation=""):
    key = word.casefold()
    base = lemma(key)
    if base == key:
        return ""
    if key.endswith("ing"):
        label = "现在分词或动名词"
    elif key in {"written", "frozen", "gone", "driven"}:
        label = "过去分词"
    elif key.endswith("s"):
        noun = base in {"file", "app", "issue", "error", "message", "word", "sentence", "line",
                        "folder", "car", "brand", "vehicle", "wallet", "transaction", "permission", "backup"}
        if key == "changes" and re.search("改动|修改内容|更改|变更", translation):
            noun = True
        label = "名词复数" if noun else "第三人称单数"
    else:
        label = "过去式或过去分词" if key.endswith("ed") or key in {"made", "sent", "learnt"} else "过去式"
    return label


# Phrase boundaries are matched against the source, not the translated text.
PHRASES = {
    "default settings": "默认设置", "quit unexpectedly": "意外退出", "the app freezes": "应用卡住", "should save": "应该保存",
    "not responding": "没有响应", "right away": "立即", "look up": "查找",
    "run out of": "用完", "take care of": "照顾", "as soon as possible": "尽快",
    "original file": "原文件", "test file": "测试文件", "reproduce the issue": "复现问题",
    "error message": "错误信息", "try again": "再试一次", "new chat": "新对话",
    "log in": "登录", "sign in": "登录", "sign out": "退出登录", "turn off": "关闭",
    "turn on": "打开", "back up": "备份", "by mistake": "不小心", "in advance": "提前",
    "step by step": "一步一步地", "at least": "至少", "for example": "例如",
    "make sure": "确保", "instead of": "而不是", "not working": "无法正常工作",
}


def local_phrases(text, translation="", core=()):
    phrases = []
    for phrase, meaning in PHRASES.items():
        match = re.search(r"(?<![\w'-])" + re.escape(phrase) + r"(?![\w'-])", text, re.I)
        if not match:
            continue
        if phrase == "should save" and "保存" not in translation:
            continue
        if phrase == "look up" and not re.search("查|搜索", translation):
            continue
        if phrase == "not responding" and re.search("回复|回信|回话", translation):
            meaning = "没有回复"
        phrases.append((match.group(), meaning))
    return phrases
