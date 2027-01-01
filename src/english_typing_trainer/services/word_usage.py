"""Read-only, occurrence-specific spelling and usage for collected words."""
from __future__ import annotations

import re

from english_typing_trainer.services.context_gloss import clean_meaning, part_label, sentence_gloss
from english_typing_trainer.services.lexicon import FORMS
from english_typing_trainer.services.study_words import annotated_meaning, is_known_word, resolve_meaning


# Only downcase known ordinary words. A sentence boundary alone is not
# evidence that a title-cased name (e.g. Windows, English) should change.
_COMMON = frozenset("""
    a an the any each every some all no one two three both other more many few most
    this these those that we you he she it they my your its our their me us them
    what who where when why how which if and or but because so as before after
    with without in on by to for at from about of into out up down
    not do does did is was are were be been have has had can could will would should
    please thank thanks hello hi sorry yes sure okay good great very now today
    yesterday tomorrow often always never sometimes first then next last finally
    likely unexpected unexpectedly setting settings default cause causes caused causing
    reduce reduces reduced reducing explain explains explained explaining difference
    differences report reports reporting reported records simple important problem
    problems close closes closed closing find found show tell ask help keep give
    get take add remove compare list select choose return set reset build update
    install enable disable allow press enter wait print connect verify identify
    search review describe provide confirm ensure include avoid cost costs steps
    step logs result results data input output example examples time name value
    bank light right charge difficult easy clear correct possible machine
    practice repeat answer slow slowly quick quickly understand remember
    listen watch speak finish view share protect calculate collect prepare
    password account user section session page book table text window tool
    tools people call contact move drag switch turn touch improve device system
""".split())
_INITIAL = re.compile(r"""[\s"'“‘«（(\[]*""")
_WORD = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")


def _occurrence(word, sentence, offset):
    """Prefer the selected occurrence. Old imports can lack reliable offsets."""
    if not sentence or not word:
        return None
    matches = [m for m in _WORD.finditer(sentence) if m[0].casefold() == word.casefold()]
    return next((m for m in matches if m.start() == offset), matches[0] if len(matches) == 1 else None)


def practice_form(word: str, sentence: str = "", offset: int = 0) -> str:
    if not word.isascii() or not word.isalpha() or not word.istitle():
        return word
    key = word.lower()
    if key not in _COMMON and key not in FORMS and not is_known_word(key) and key not in _ROLES:
        return word
    match = _occurrence(word, sentence, offset)
    if match and _INITIAL.fullmatch(sentence[:match.start()]):
        return key
    return word


# Contrast a few high-frequency verb/noun pairs only where the local syntax
# identifies the role. Other words fall back to the paired sentence or cache.
_ROLES = {
    "report": ("报告", "报告"),
    "record": ("记录", "记录"),
    "change": ("更改", "变化"),
    "file": ("提交", "文件"),
    "check": ("检查", "检查"),
    "save": ("保存", "保存"),
    "test": ("测试", "测试"),
    "fix": ("修复", "解决办法"),
    "run": ("运行", "运行"),
    "use": ("使用", "用途"),
    "export": ("导出", "导出"),
    "import": ("导入", "导入"),
    "click": ("点击", "点击"),
    "update": ("更新", "更新"),
    "request": ("请求", "请求"),
    "copy": ("复制", "副本"),
    "list": ("列出", "列表"),
    "start": ("启动", "开始"),
    "log": ("记录", "日志"),
}
_OBJECTS = frozenset("a an the any all this that these those your our my its each every both some no it them me us what how whether".split())
_DETERMINERS = _OBJECTS - {"it", "them", "me", "us", "what", "how", "whether"} | {"their", "his", "her", "another"}
_VERB_PREFIXES = frozenset("please can could will would should must may might never don't cannot".split())
_BUTTONS = {"save": "保存", "export": "导出", "import": "导入", "open": "打开"}
_NOUN_GLOSSES = {"支票", "账单", "档案", "文件"}
_VERB_GLOSSES = {"提交", "归档", "查看", "核对", "节省", "挽救", "拯救", "储存", "跑", "经营", "执行", "报告、列出", "列出"}


def _role(word, sentence, translation, offset):
    key = word.casefold()
    if key not in _ROLES and key not in {"settings", "default", "open", "saved", "saves", "saving"}:
        return "", ""
    match = _occurrence(word, sentence, offset)
    if not match:
        return "", ""
    before = sentence[:match.start()]
    after = sentence[match.end():]
    previous = re.search(r"([a-z'’]+)\s+$", before, re.I)
    following = re.match(r"\s+([a-z]+)", after, re.I)
    left = previous[1].lower().replace("’", "'") if previous else ""
    right = following[1].lower() if following else ""
    if key in {"save", "saved", "saves", "saving"}:
        obj = re.match(r"\s+(?:(?:the|a|my|our|your|their|his|her|its|some|more|this|that|much|all)\s+){0,2}(\w+)", after, re.I)
        if obj:
            noun = obj[1].lower()
            if noun in {"life", "lives", "child", "children", "patient", "victim", "people"}:
                return "v.", "挽救"
            if noun in {"money", "cash", "time", "energy", "water", "space", "paper", "fuel", "costs"}:
                return "v.", "节省"
            if noun in {"file", "files", "changes", "work", "document", "draft", "settings", "photo", "image", "data"}:
                return "v.", "保存"
    if key == "settings":
        return "n.", "设置"
    if key == "default" and right in ("setting", "settings"):
        return "adj.", "默认的"
    if key in _BUTTONS and left in {"click", "press", "select", "tap"}:
        return "n.", _BUTTONS[key]
    if key not in _ROLES:
        return "", ""
    verb, noun = _ROLES[key]
    if left in _DETERMINERS or (key == "report" and left in {"final", "annual", "weekly", "daily", "detailed", "status"}):
        return "n.", noun
    initial = _INITIAL.fullmatch(before)
    object_follows = right in _OBJECTS or right in {
        "errors", "differences", "changes", "files", "settings", "issues", "problems",
        "data", "results", "logs", "messages", "bugs", "details",
    }
    if left in _VERB_PREFIXES or ((initial or left in {"to", "we", "you", "they", "i"}) and object_follows):
        if key == "report" and (re.match(r"\s+(?:(?:any|all|the|these)\s+)?differences?\b", after, re.I)
                                or "列出" in translation):
            return "v.", "报告、列出"
        return "v.", verb
    return "", ""


def context_usage(word, sentence, translation, *, offset=0, stored="", context_pos="",
                  dictionary_pos="", manual=False, expressions=()):
    """Return (part of speech, meaning) without mutating source, dictionary or scheduler."""
    pos = context_pos or dictionary_pos
    if manual:
        return part_label("", "", pos), stored
    saved = clean_meaning(stored, word)
    saved = re.sub(r"^(?:n|v|adj|adv|vt|vi)\.\s*", "", saved, flags=re.I)
    role, gloss = _role(word, sentence, translation, offset)
    annotation = annotated_meaning(word, expressions)
    paired = sentence_gloss(word, sentence, translation)
    if annotation:
        return role or part_label(word, annotation, pos), annotation
    if role == "v." and word.casefold() in {"save", "saved", "saves", "saving"}:
        variants = re.split(r"[、,，;；/]\s*", saved)
        if gloss in {"节省", "挽救"} and saved in {"", "保存", "省", "救"}:
            return role, gloss
        if len(variants) > 1 and gloss in variants and any(v in {"节省", "挽救"} for v in variants):
            return role, gloss
    if role:
        # Only take a translated alternative if it agrees with the selected
        # occurrence's role (e.g. "File the file" contains both meanings).
        choices = _ROLES.get(word.casefold(), ())
        incompatible = _NOUN_GLOSSES if role == "v." else _VERB_GLOSSES
        if paired and paired in translation and paired not in choices and paired not in incompatible:
            gloss = paired
        if (not saved or saved in choices or saved in incompatible
                or (context_pos and part_label("", "", context_pos) != role)):
            return role, gloss
        return role, saved
    meaning = saved or resolve_meaning(word, sentence, translation, pos=pos)
    if paired and saved and saved not in translation:
        # A generic dictionary sense can be contradicted by this very sentence.
        if paired in translation and (not context_pos or word.casefold() in {"bank", "cause", "causes", "likely", "explain"}):
            meaning = paired
        elif part_label(word, paired, pos) != part_label(word, saved, pos):
            meaning = paired
    return part_label(word, meaning, pos), meaning
