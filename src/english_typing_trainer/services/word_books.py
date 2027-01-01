"""A read-only projection of existing vocabulary and source contexts into books."""
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from fsrs import Card

from english_typing_trainer.services.lexicon import lemma
from english_typing_trainer.services.study_words import resolve_meaning
from english_typing_trainer.services.word_usage import context_usage, practice_form
from english_typing_trainer.services.word_senses import annotate, set_flags


@dataclass(frozen=True)
class Source:
    book: str
    title: str
    label: str
    text: str
    translation: str
    meaning: str
    form: str
    context_id: int
    entry_id: int
    pos: str = ""
    lesson: str = ""
    day: str = ""
    course_id: str = ""
    lesson_id: str = ""
    key: str = ""
    created: str = ""
    manual: bool = False


class WordBooks:
    def __init__(self, context):
        self.ctx = context
        self.vocab = getattr(context, "vocabulary_learning_service", None)
        self.conn = context.database.connect()
        self.courses = {c.stable_key: c for c in context.course_repository.list_courses()} if context.course_repository else {}
        self.days = {}
        for course in self.courses.values():
            i = 0
            for level in course.levels:
                for unit in level.units:
                    for lesson in unit.lessons:
                        i += 1
                        self.days[course.stable_key, lesson.lesson_id] = (lesson, f"第 {i} 天")
        self.entries = {}
        self.by_id = {}
        self.books = {"all": "全部生词"}
        self.counts = Counter()
        self._load()
        self.sense_for = annotate(self.conn, self.entries)

    def _source(self, c):
        word = c["source_word"]
        def details(text, translation, expressions=()):
            pos, meaning = context_usage(
                word, text, translation, stored=c["contextual_meaning_zh"],
                offset=c["start_offset"], manual=c["is_manual"],
                context_pos=c["contextual_part_of_speech"], dictionary_pos=c["primary_part_of_speech"],
                expressions=expressions,
            )
            form = practice_form(word, text, c["start_offset"])
            return text, translation, meaning, form, c["id"], c["vocabulary_entry_id"], pos

        if c["course_stable_key"]:
            stable = c["course_stable_key"]
            course = self.courses.get(stable)
            key = c["item_stable_key"]
            sentence = self.ctx.course_repository.get_sentence_by_stable_key(key) if key and course else None
            title = course.title if course else "暂不可用 · " + stable
            book = "course:" + stable
            if course and sentence and (stable, sentence.lesson_id) in self.days:
                lesson, day = self.days[stable, sentence.lesson_id]
                return Source(book, title, title + " · " + day, *details(sentence.english, sentence.chinese),
                              lesson.stable_key, day + " · " + lesson.title, course.course_id, lesson.lesson_id, key)
            return Source(book, title, title, *details("", ""))
        if c["article_id"] is not None:
            book, title, label = "article:" + str(c["article_id"]), c["title"] or "原文章", c["title"] or "原文章"
        elif c["source_type"] == "dictionary" or not c["source_sentence"]:
            book, title = "daily", "日常生词"
            label = "随手词典" if c["source_type"] == "dictionary" else "手动添加"
        else:
            book, title, label = "other", "未分类", "未分类"
        text = c["source_sentence"] or c["example_en"]
        translation = c["example_zh"] if not c["example_en"] or text == c["example_en"] else ""
        expressions = ()
        if text and c["cached_text"] == text:
            translation = c["cached_zh"] or translation
            try:
                expressions = json.loads(c["cached_expressions"] or "[]") or ()
            except ValueError:
                pass
        return Source(book, title, label, *details(text, translation, expressions if isinstance(expressions, list) else ()))

    def _load(self):
        contexts = defaultdict(list)
        for c in self.conn.execute("""SELECT c.*, a.title, e.primary_part_of_speech,
                t.source_text AS cached_text, t.chinese_translation AS cached_zh,
                t.key_expressions_json AS cached_expressions
                FROM vocabulary_contexts c JOIN vocabulary_entries e ON e.id=c.vocabulary_entry_id
                LEFT JOIN articles a ON a.id=c.article_id
                LEFT JOIN article_sentences s ON s.id=c.article_sentence_id AND s.article_id=c.article_id
                LEFT JOIN sentence_translations t ON t.sentence_hash=s.sentence_hash AND t.status='completed'
                ORDER BY c.is_manual DESC,c.id DESC"""):
            contexts[c["vocabulary_entry_id"]].append(replace(
                self._source(c), created=c["created_at"], manual=bool(c["is_manual"])))
        for e in self.conn.execute("""SELECT e.id, e.normalized_word,e.display_word,e.phonetic,e.created_at,
                e.primary_part_of_speech,s.status,s.last_practiced_at,s.next_review_at
                FROM vocabulary_entries e JOIN vocabulary_learning_state s ON s.vocabulary_entry_id=e.id
                ORDER BY e.id DESC"""):
            root = lemma(e["normalized_word"])
            row = self.entries.setdefault(root, dict(e) | dict(ids=[], sources=[], root=root, mastered_ids=set()))
            if e["status"] == "mastered":
                row["mastered_ids"].add(e["id"])
            if row["status"] == "mastered" and e["status"] != "mastered":
                row.update(dict(e))
            row["ids"].append(e["id"])
            row["sources"].extend(contexts[e["id"]])
            self.by_id[e["id"]] = row
        for root, row in self.entries.items():
            if not row["sources"]:
                word = row["display_word"]
                meaning = resolve_meaning(word, pos=row["primary_part_of_speech"])
                row["sources"].append(Source("other","未分类","未分类","","",meaning,word,0,row["id"],
                                             row["primary_part_of_speech"]))
            row["books"] = {s.book: s.title for s in row["sources"]}
            self.books.update(row["books"])
            self.counts.update(row["books"].keys())
            row["forms"] = list(dict.fromkeys(s.form for s in row["sources"] if s.form))
            row["display_word"] = row["sources"][0].form or row["display_word"]
            row["primary_part_of_speech"] = row["sources"][0].pos
        self.books.setdefault("daily", "日常生词")
        self.counts["all"] = len(self.entries)

    def lessons(self, book):
        options = {s.lesson: s.day for row in self.entries.values() for s in row["sources"]
                   if s.book == book and s.lesson}
        return sorted(options.items(), key=lambda x: int(x[1].split()[1]))

    def rows(self, book="all", lesson="", status="all", query=""):
        q = query.strip().casefold()
        rows = []
        for e in self.entries.values():
            if status not in ("active", "all", "mastered") and status != e["status"]:
                continue
            sources = [s for s in e["sources"] if (book == "all" or s.book == book)
                       and (not lesson or lesson == s.lesson)]
            if status in {"active", "mastered"}:
                sources = [s for s in sources if self.sense_for.get(s.context_id, e["senses"][0]).mastered
                           == (status == "mastered")]
            if not sources:
                continue
            if q and q not in e["root"] and not any(
                q in field.casefold() for s in sources for field in (s.form, s.meaning, s.text, s.label)
            ):
                continue
            meaning = sources[0].meaning
            current = self.sense_for.get(sources[0].context_id, e["senses"][0])
            state = "mastered" if current.mastered and (status == "mastered" or all(
                self.sense_for.get(s.context_id, current).mastered for s in sources)) else e["status"]
            label = sources[0].label if not sources[0].day or book == "all" else sources[0].day
            rows.append(e | dict(selected_sources=sources, meaning_zh=meaning, occurrence_count=len(sources),
                                 display_word=sources[0].form or e["display_word"], primary_part_of_speech=sources[0].pos,
                                 selected_sense=current, status=state,
                                 article_title=label, is_archived=False, note="", meaning=meaning, mastery_level=0))
        return rows

    def expand(self, ids):
        return list(dict.fromkeys(i for k in ids if k in self.by_id for i in self.by_id[k]["ids"]))

    def set_sense_mastered(self, context_id, mastered):
        sense = self.sense_for[context_id]
        row = self.by_id[sense.sample.entry_id]
        if sense.mastered == mastered:
            return
        with self.ctx.database.transaction() as db:
            set_flags(db, row, {sense.anchor: mastered})
            all_done = mastered and all(s.mastered or s is sense for s in row["senses"])
            for eid in row["ids"]:
                state = self.vocab.repository.get_state(eid)
                if all_done != (state.status == "mastered"):
                    state.status = "mastered" if all_done else "learning"
                    state.mastered_at = datetime.now() if all_done else None
                    self.vocab.repository.update_state(db, state)

    def set_mastered(self, ids, flag):
        entry_ids = self.expand(ids)
        now = datetime.now(timezone.utc)
        with self.ctx.database.transaction() as db:
            for root in {self.by_id[i]["root"] for i in entry_ids}:
                row = self.entries[root]
                if row["sense_count"] > 1:
                    set_flags(db, row, {s.anchor: flag for s in row["senses"]})
                else:
                    db.executemany("DELETE FROM word_sense_marks WHERE context_id=?",
                                   [(s.context_id,) for s in row["sources"]])
            for i in entry_ids:
                state = self.vocab.repository.get_state(i)
                if state is None or (state.status == "mastered") == flag:
                    continue
                state.status = "mastered" if flag else "learning"
                state.mastered_at = datetime.now() if flag else None
                if not flag:
                    state.next_review_at = None
                    for rec in db.execute("""SELECT id FROM vocabulary_review_cards
                                             WHERE vocabulary_entry_id=? AND is_suspended=0""", (i,)).fetchall():
                        repo = self.ctx.fsrs_review_service.repository
                        card = repo.get_card(rec[0])
                        if card.due_at_utc > now:
                            payload = Card.from_json(card.fsrs_card_json)
                            payload.due = card.due_at_utc = now
                            card.fsrs_card_json = payload.to_json()
                            repo.update_card(db, card, now)
                self.vocab.repository.update_state(db, state)
        return entry_ids
