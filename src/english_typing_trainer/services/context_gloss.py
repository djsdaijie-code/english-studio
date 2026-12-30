"""Resolve a short Chinese gloss using only evidence from the selected sentence."""
import re

from english_typing_trainer.services.lexicon import family, lemma


def word_pattern(word):
    forms = family(word)
    pieces = [re.escape(s).replace("'", "['‘’]").replace(r"\-", "[-–—]") for s in forms]
    return re.compile(r"(?<![a-z])(?:" + "|".join(pieces) + r")(?![a-z])", re.I)


def clean_meaning(text, word):
    text = (text or "").strip()
    if not re.search("[一-龥]", text):
        return ""
    if word and text.casefold().startswith(word.casefold()):
        text = re.sub(r"^" + re.escape(word) + r"(?:\s*[:：—-]\s*|\s+)", "", text, flags=re.I)
    if word and word_pattern(word).search(text):
        return ""
    if re.search("暂无|待补充|待补义|未找到|无释义|待查询|查询中|右键重试", text):
        return ""
    return text


# Match Chinese alternatives in the translation of this exact occurrence.
# Never look up a different sentence just because it contains the same word.
_SENSES = {
    "cause": ("导致", "引起", "造成", "引发", "原因", "起因", "病因", "事业"),
    "respond": ("回复", "回应", "响应", "反应", "回答"),
    "reduce": ("减少", "降低", "缩减", "减轻", "减小", "削减", "缩小", "压低"),
    "explain": ("解释", "说明", "讲解", "讲清楚"),
    "unexpectedly": ("意外地", "出乎意料", "突然", "没想到"),
    "save": ("节省", "挽救", "拯救", "保存", "储存", "救", "省"),
    "freeze": ("结冰", "冷冻", "冻结", "卡住", "卡死"),
    "reproduce": ("繁殖", "复现", "重现", "复制"),
    "run": ("运行", "跑步", "经营", "运转", "执行", "跑"),
    "file": ("文件", "档案", "提交", "归档"),
    "check": ("检查", "查看", "核对", "支票", "账单"),
    "charge": ("充电", "收费", "指控", "费用", "负责"),
    "bank": ("银行", "河岸", "岸边"),
    "light": ("轻便", "点亮", "灯光", "光线", "浅色"),
    "right": ("右边", "右侧", "权利", "正确"),
}
_COMMON = {
    "explain": "解释", "reduce": "减少，降低", "unexpectedly": "意外地",
    "likely": "可能的", "any": "任何（一个）",
}
_FORMS = {form: base for base in ("cause", "reduce", "explain")
          for form in (base + "s", base.rstrip("e") + "ing", base.rstrip("e") + "ed")}


def sentence_gloss(word, sentence="", translation="", pos=""):
    """Use local grammar for polysemy, then match short translation equivalents."""
    form = word.casefold().replace("’", "'")
    key = _FORMS.get(form, lemma(form))
    text = (sentence or "").casefold()
    zh = translation or ""
    if key in ("default", "settings") and re.search(r"\bdefault settings\b", text):
        return "默认的" if key == "default" else "设置"
    if key == "cause":
        if re.search(r"\b(?:the|a|an|its|this|that|root|likely|possible|main|common|underlying|real|probable) causes?\b|\bcauses? of\b", text):
            if "事业" in zh:
                return "事业"
            return "起因" if "起因" in zh else "原因"
        if form in ("caused", "causing") or re.search(
            r"\bwhat causes\b|\b(?:can|could|will|may|might|would|to|can’t|cannot|does|did) cause\b|\bcauses? (?:the|a|an|this|it)\b", text
        ):
            return next((s for s in _SENSES[key][:4] if s in zh), "导致")
    if key == "likely":
        if re.search(r"\blikely to\b|\b(?:will|would) likely\b", text):
            return "很可能"
        return "可能的"
    if key == "any":
        if "任何" in zh:
            return "任何"
        if re.search(r"\b(?:not|never|without|no)\s+any\b|n['’]t (?:\w+ )?any\b", text):
            return "任何（用于否定句）"
        if "?" in text:
            return "一些（用于疑问句）"
        if "所有" in zh:
            return "所有"
    if key == "respond" and re.search(r"\b(?:not|stopped) responding\b", text):
        if "回复" not in zh and "回应" not in zh and ("响应" in zh or re.search(r"\b(?:app|program|server|window)\b", text)):
            return "响应"
    matches = [s for s in _SENSES.get(key, ()) if s in zh]
    matches = [s for s in matches if not any(s != other and s in other for other in matches)]
    if len(matches) == 1:
        return matches[0]
    if key == "cause":
        return {"noun": "原因", "n.": "原因", "verb": "导致", "v.": "导致"}.get((pos or "").lower().strip(), "")
    return _COMMON.get(key, "")


def part_label(word, meaning, pos):
    pos = (pos or "").strip()
    if word.casefold() in ("cause", "causes", "causing", "caused"):
        if meaning in _SENSES["cause"][:4]:
            return "v."
        if meaning in _SENSES["cause"][4:]:
            return "n."
    if word.casefold() in ("explain", "reduce", "responding"):
        return "v."
    if word.casefold() == "likely" and meaning in ("可能的", "很可能"):
        return "adj." if meaning == "可能的" else "adv."
    if word.casefold() == "unexpectedly":
        return "adv."
    return {"noun": "n.", "verb": "v.", "adjective": "adj.", "adverb": "adv.",
            "determiner": "限定词", "pronoun": "代词"}.get(pos.casefold(), pos)
