"""Group saved examples by evidence, without overwriting the source contexts."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import re

from english_typing_trainer.database.sense_reviews import prepare_senses


# Narrow, headword-specific equivalents. Similar Chinese substrings, shared
# parts of speech or a common English lemma alone do not imply equivalence.
_EQUIVALENTS = {
    "save": {"保存": "保存 存储 储存 存盘 保存文件 保存到本地 存档 保存文档",
             "节省": "节省 节约 省下 省 节省时间 节省金钱 省钱 节约时间",
             "挽救": "挽救 拯救 救 救助 挽救生命 救命 救人 救活"},
    "report": {"报告": "报告 汇报 上报 报告差异 汇报差异"},
    "respond": {"回应": "回应 响应 作出回应 作出反应"},
    "bank": {"河岸": "岸边 河岸 河岸边"},
    "reduce": {"减少": "减少 降低 减小 缩减"},
    "explain": {"解释": "解释 说明 讲解 讲清楚"},
}
_ALIASES = {root: {word: key for key, equivalents in values.items() for word in equivalents.split()}
            for root, values in _EQUIVALENTS.items()}


def key_for(root, pos, meaning):
    text = re.sub(r"\s+|[。！]+$", "", meaning or "")
    aliases = _ALIASES.get(root, {})
    terms = {aliases.get(t, t) for t in re.split("[、,，;；/]", text) if t}
    if root == "report" and pos == "v." and terms == {"报告", "列出"}:
        terms = {"报告"}
    # Keep unmatched alternatives together, never merge on just one synonym.
    return pos, tuple(sorted(terms))


@dataclass(frozen=True)
class Sense:
    anchor: int
    sources: tuple
    primary: bool
    mastered: bool
    card_id: int | None
    due: str
    reviewed: str
    created: str
    suspended: bool

    @property
    def sample(self):
        return next((s for s in self.sources if s.meaning and s.text), self.sources[0])

    @property
    def status(self):
        if self.mastered:
            return "已掌握"
        if not self.reviewed:
            return "待学习"
        return "复习中"

    def includes(self, cid):
        return any(s.context_id == cid for s in self.sources)


def annotate(db, entries):
    """Project the old meaning card onto its actual example, never all senses."""
    prepare_senses(db)
    marks = dict(db.execute("SELECT context_id,mastered FROM word_sense_marks"))
    cards = defaultdict(list)
    for card in db.execute("""SELECT id,vocabulary_entry_id,vocabulary_context_id,card_type,
        due_at_utc,last_reviewed_at_utc,is_suspended FROM all_word_cards WHERE card_type IN ('meaning','spelling')"""):
        cards[card["vocabulary_entry_id"]].append(card)
    lookup = {}
    for root, row in entries.items():
        sources = row["sources"]
        groups = defaultdict(list)
        known_pos = defaultdict(set)
        for s in sources:
            if s.pos:
                known_pos[key_for(root, s.pos, s.meaning)[1]].add(s.pos)
        for s in sources:
            pos, gloss = key_for(root, s.pos, s.meaning)
            if not pos and len(known_pos[gloss]) == 1:
                pos = next(iter(known_pos[gloss]))
            groups[pos, gloss].append(s)
        # Untranslated examples stay intact. Don't manufacture an extra quiz
        # from a blank gloss or borrow another example's answer.
        own = [c for i in row["ids"] for c in cards[i]]
        primary_cards = [c for c in own if c["card_type"] == "meaning" and c["id"] > 0]
        old = min(primary_cards, key=lambda c:c["id"], default=None)
        ids = {s.context_id for s in sources}
        primary = old["vocabulary_context_id"] if old else None
        if primary not in ids:
            primary = min(ids)
        inherited_ids = set()
        for eid in row["mastered_ids"]:
            original_ids = {s.context_id for s in sources if s.entry_id == eid}
            if original_ids:
                original = next((card["vocabulary_context_id"] for card in primary_cards
                                 if card["vocabulary_entry_id"] == eid
                                 and card["vocabulary_context_id"] in original_ids), min(original_ids))
                inherited_ids.add(original)
        # A bare dictionary lookup (no example or part of speech) is a
        # supplementary source, not evidence of a new, testable meaning.
        protected = ids.intersection(marks) | {c["vocabulary_context_id"] for c in own}
        protected.update(inherited_ids)
        supported = [group for (_, gloss), group in groups.items()
                     if gloss and any(s.text or s.pos or s.manual or s.context_id in protected for s in group)]
        # When a saved card has no gloss yet, its history must not transfer to
        # a later, better documented example.
        unlabelled_history = any(not s.meaning and s.context_id in protected for s in sources)
        if len(supported) <= 1 and not unlabelled_history:
            groups = {None: sources}
        senses = []
        for group in groups.values():
            cids = {s.context_id for s in group}
            first = primary in cids
            linked = [c for c in own if c["card_type"] == "meaning" and c["vocabulary_context_id"] in cids]
            card = old if first and old else min(linked, key=lambda c:c["id"], default=None)
            anchor = card["vocabulary_context_id"] if card and card["vocabulary_context_id"] in cids else min(cids)
            flag = next((marks[i] for i in sorted(cids, reverse=True) if i in marks), None)
            inherited = bool(cids & inherited_ids)
            mastered = bool(flag) if flag is not None else inherited
            created = min(s.created for s in group)
            sense = Sense(anchor, tuple(group), first, mastered, card["id"] if card else None,
                          card["due_at_utc"] if card else "", card["last_reviewed_at_utc"] if card else "",
                          created, bool(card and card["is_suspended"]))
            senses.append(sense)
            for cid in cids:
                if cid:
                    lookup[cid] = sense
        row["senses"] = sorted(senses, key=lambda s:s.anchor)
        row["sense_count"] = len(senses)
        row["spelling"] = next((c for c in own if c["card_type"] == "spelling"), None)
        if all(s.mastered for s in senses):
            row["status"] = "mastered"
        elif row["status"] == "mastered":
            row["status"] = "learning"
    return lookup


def set_flags(db, row, changes):
    """Persist per-source flags so a later gloss correction keeps the example's history."""
    for sense in row["senses"]:
        value = changes.get(sense.anchor, sense.mastered)
        db.executemany("""INSERT INTO word_sense_marks(context_id,mastered) VALUES (?,?)
            ON CONFLICT(context_id) DO UPDATE SET mastered=excluded.mastered""",
            [(s.context_id, int(value)) for s in sense.sources if s.context_id])
