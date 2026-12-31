from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from threading import Lock

from english_typing_trainer.database.manager import DatabaseManager
from english_typing_trainer.database.vocabulary_learning_repository import VocabularyLearningRepository
from english_typing_trainer.models.vocabulary import VocabularyAttempt, VocabularyContext, VocabularyEntry
from english_typing_trainer.models.learning_content import LearningContentRef
from english_typing_trainer.services.dictionary_provider import DictionaryProvider, DictionaryProviderError, DictionaryResult
from english_typing_trainer.services.word_explanation_provider import DeepSeekWordExplanationProvider, WordExplanationResult
from english_typing_trainer.services.word_normalization import WordNormalizationService
from english_typing_trainer.services.lexicon import family, lemma
from english_typing_trainer.services.context_gloss import clean_meaning
from english_typing_trainer.services.word_usage import practice_form


# Match punctuation variants without changing the example's original positions.
DICTIONARY_PUNCTUATION = str.maketrans("’‘–—", "''--")


def _dictionary_source(context: VocabularyContext) -> VocabularyContext:
    if context.source_type != "dictionary" or context.end_offset > context.start_offset:
        return context
    text = context.source_sentence
    match = re.search(
        r"(?<![A-Za-z])" + re.escape(context.source_word.translate(DICTIONARY_PUNCTUATION)) + r"(?![A-Za-z])",
        text.translate(DICTIONARY_PUNCTUATION), re.I,
    )
    if not match:
        return context
    start, end = match.span()
    return replace(context, source_word=text[start:end], start_offset=start, end_offset=end)


@dataclass(slots=True)
class CollectionResult:
    entry: VocabularyEntry
    context: VocabularyContext
    entry_created: bool
    context_created: bool


class VocabularyLearningService:
    def __init__(self, database: DatabaseManager, normalization: WordNormalizationService) -> None:
        self.database=database; self.normalization=normalization
        self.repository=VocabularyLearningRepository(database.connect); self._dictionary_inflight=set(); self._ai_inflight=set(); self._lock=Lock()
        self._context_resolver: Callable[[VocabularyContext], str] | None = None

    def set_context_resolver(
        self, resolver: Callable[[VocabularyContext], str] | None
    ) -> None:
        self._context_resolver = resolver

    def _identity(self, raw_word):
        parts = raw_word.strip().split()
        if len(parts) == 1:
            normalized, display = self.normalization.validate_selection(raw_word)
            for form in dict.fromkeys([normalized, *family(normalized)]):
                if self.repository.get_by_word(form):
                    return form, display
            return lemma(normalized), display
        if not 2 <= len(parts) <= 8 or not all(self.normalization.is_valid_word(p) for p in parts):
            raise ValueError("请输入一个英文单词或最多八个词的短语。")
        display = " ".join(parts)
        return display.lower().replace("’", "'"), display

    def collect(self, raw_word: str, *, sentence: str="", article_id: int|None=None,
                article_sentence_id: int|None=None, start_offset: int=0, end_offset: int|None=None,
                typing_target_count: int=5,
                content_ref: LearningContentRef | None = None) -> CollectionResult:
        normalized,display=self._identity(raw_word)
        entry=self.repository.get_by_word(normalized); created=entry is None
        with self.database.transaction() as connection:
            if entry is None:
                headword = practice_form(display, sentence, start_offset)
                entry=self.repository.create_entry(connection,VocabularyEntry(normalized,headword,lemma=normalized))
            assert entry.id is not None
            context,context_created=self.repository.add_context(connection,VocabularyContext(
                entry.id,
                display,
                "" if content_ref is not None else sentence,
                None if content_ref is not None else article_id,
                None if content_ref is not None else article_sentence_id,
                start_offset,
                end_offset if end_offset is not None else start_offset+len(display),
                source_type=(content_ref.source_type if content_ref is not None else "article"),
                course_stable_key=(content_ref.course_stable_key if content_ref is not None else ""),
                item_stable_key=(content_ref.item_stable_key if content_ref is not None else ""),
                content_version=(content_ref.content_version if content_ref is not None else ""),
            ))
            self.repository.ensure_state(connection,entry.id,typing_target_count)
        return CollectionResult(entry,self._resolve_context(context),created,context_created)

    def collect_dictionary_word(
        self,
        word: str,
        meaning_zh: str = "",
        example_en: str = "",
        example_zh: str = "",
        *,
        dictionary: DictionaryResult | None = None,
        typing_target_count: int = 5,
    ) -> CollectionResult:
        """Reuse a completed lookup locally, preserving other sources and learning state."""
        normalized, display = self._identity(word)
        example = example_en.strip()
        with self.database.transaction() as connection:
            entry = self.repository.get_by_word(normalized)
            created = entry is None
            if entry is None:
                entry = self.repository.create_entry(
                    connection, VocabularyEntry(normalized, practice_form(display, example), lemma=normalized)
                )
            assert entry.id is not None
            entry_id = entry.id
            if dictionary and self._fill_dictionary(connection, entry, dictionary):
                entry = self.repository.get_entry(entry_id)
                assert entry is not None
            context, context_created = self.repository.add_context(
                connection,
                _dictionary_source(VocabularyContext(
                    entry_id,
                    source_type="dictionary",
                    source_word=display,
                    source_sentence=example,
                    contextual_part_of_speech=entry.primary_part_of_speech,
                    contextual_meaning_zh=meaning_zh.strip(),
                    example_en=example,
                    example_zh=example_zh.strip(),
                    ai_status="ready" if meaning_zh.strip() else "pending",
                )),
            )
            self.repository.ensure_state(connection, entry_id, typing_target_count)
        return CollectionResult(entry, self._resolve_context(context), created, context_created)

    def fill_dictionary_if_missing(self, word: str, dictionary: DictionaryResult | None) -> bool:
        """Apply a late lookup only if its original word still exists and needs it."""
        normalized = self.normalization.normalize(word)
        if not normalized or dictionary is None:
            return False
        with self.database.transaction() as connection:
            entry = self.repository.get_by_word(normalized)
            return entry is not None and self._fill_dictionary(connection, entry, dictionary)

    def _fill_dictionary(
        self, connection: sqlite3.Connection, entry: VocabularyEntry, dictionary: DictionaryResult
    ) -> bool:
        if (entry.id is None or entry.dictionary_status == "ready"
                or self.normalization.normalize(dictionary.query_word) != entry.normalized_word):
            return False
        lemma = entry.lemma
        if not lemma or lemma == entry.normalized_word:
            lemma = dictionary.word.lower() or entry.normalized_word
        self.repository.update_dictionary(
            connection, entry.id, lemma=lemma,
            phonetic=entry.phonetic or dictionary.phonetic,
            part_of_speech=entry.primary_part_of_speech or dictionary.primary_part_of_speech,
            status="ready", payload=entry.dictionary_payload or dictionary.payload,
        )
        return True

    def enrich_dictionary(self, entry_id: int, provider: DictionaryProvider, *, force: bool=False) -> VocabularyEntry:
        entry=self.repository.get_entry(entry_id)
        if not entry: raise ValueError("未找到单词。")
        if entry.dictionary_status=="ready" and not force: return entry
        if entry.dictionary_status=="not_found" and entry.dictionary_fetched_at and not force and datetime.now()-entry.dictionary_fetched_at<timedelta(days=7): return entry
        with self._lock:
            if entry_id in self._dictionary_inflight: return entry
            self._dictionary_inflight.add(entry_id)
        try:
            result=None
            for candidate in self.normalization.safe_lemma_candidates(entry.normalized_word):
                try: result=provider.lookup(candidate); break
                except DictionaryProviderError as exc:
                    if exc.category!="not_found": raise
            if result is None:
                with self.database.transaction() as connection:
                    self.repository.update_dictionary(connection,entry_id,lemma=entry.normalized_word,phonetic="",part_of_speech="",status="not_found",payload={})
            else:
                with self.database.transaction() as connection:
                    self.repository.update_dictionary(connection,entry_id,lemma=result.word.lower(),phonetic=result.phonetic,
                        part_of_speech=result.primary_part_of_speech,status="ready",payload=result.payload)
            return self.repository.get_entry(entry_id)  # type: ignore[return-value]
        finally:
            with self._lock: self._dictionary_inflight.discard(entry_id)

    def lookup_dictionary(self, entry_id: int, provider: DictionaryProvider) -> DictionaryResult | None:
        with self.database.independent_connection() as connection:
            row=connection.execute("SELECT normalized_word FROM vocabulary_entries WHERE id=?",(entry_id,)).fetchone()
        if not row: raise ValueError("未找到单词。")
        for candidate in self.normalization.safe_lemma_candidates(row["normalized_word"]):
            try: return provider.lookup(candidate)
            except DictionaryProviderError as exc:
                if exc.category != "not_found": raise
        return None

    def apply_dictionary_result(self, entry_id: int, result: DictionaryResult | None) -> VocabularyEntry:
        entry=self.repository.get_entry(entry_id)
        if not entry: raise ValueError("未找到单词。")
        with self.database.transaction() as connection:
            if result is None:
                self.repository.update_dictionary(connection,entry_id,lemma=entry.normalized_word,phonetic="",part_of_speech="",status="not_found",payload={})
            else:
                self.repository.update_dictionary(connection,entry_id,lemma=result.word.lower(),phonetic=result.phonetic,
                    part_of_speech=result.primary_part_of_speech,status="ready",payload=result.payload)
        return self.repository.get_entry(entry_id)  # type: ignore[return-value]

    def build_explanation_request(self, context_id: int) -> tuple[dict[str, object], VocabularyContext]:
        context=self.repository.get_context(context_id)
        if not context: raise ValueError("未找到来源语境。")
        context=self._resolve_context(context)
        entry=self.repository.get_entry(context.vocabulary_entry_id)
        if not entry: raise ValueError("未找到单词。")
        definitions=[]
        if isinstance(entry.dictionary_payload,list) and entry.dictionary_payload:
            from english_typing_trainer.services.dictionary_provider import parse_dictionary_payload
            try: definitions=parse_dictionary_payload(entry.normalized_word,entry.dictionary_payload).definitions
            except Exception: pass
        return {"word":context.source_word,"lemma":entry.lemma or entry.normalized_word,
                "sentence":context.source_sentence,"dictionary_summary":definitions},context

    def source_context(self, context_id: int) -> VocabularyContext | None:
        context = self.repository.get_context(context_id)
        return self._resolve_context(context) if context else None

    def cache_review_gloss(self, context_id: int, word: str, sentence: str, result: WordExplanationResult,
                           *, replace_meaning: str | None = None, save_details: bool = False):
        """Validate the exact source again after the network round trip."""
        gloss = clean_meaning(result.meaning_in_context_zh, word)
        if not gloss or len(gloss) > 20 or result.word.casefold() != word.casefold():
            return None
        with self.database.transaction() as db:
            ctx = self.source_context(context_id)
            if not ctx or ctx.is_manual or ctx.source_word != word:
                return None
            if (ctx.source_sentence or ctx.example_en) != sentence:
                return None
            # A refresh may replace only the value visible when it started.
            if replace_meaning is not None:
                if ctx.contextual_meaning_zh != replace_meaning:
                    return None
            elif clean_meaning(ctx.contextual_meaning_zh, word):
                return ctx
            if save_details and isinstance(result, WordExplanationResult) and ctx.source_type != "dictionary":
                self.repository.update_explanation(db, context_id, replace(result, meaning_in_context_zh=gloss))
            else:
                db.execute("""UPDATE vocabulary_contexts
                    SET contextual_meaning_zh=?, contextual_part_of_speech=?, updated_at=?
                    WHERE id=? AND is_manual=0 AND contextual_meaning_zh=?""",
                    (gloss, result.part_of_speech or ctx.contextual_part_of_speech, datetime.now().isoformat(timespec="seconds"),
                     context_id, ctx.contextual_meaning_zh))
        return self.repository.get_context(context_id)

    def apply_explanation_result(self, context_id: int, result: WordExplanationResult) -> VocabularyContext:
        with self.database.transaction() as connection: self.repository.update_explanation(connection,context_id,result)
        context=self.repository.get_context(context_id)
        if context is None: raise ValueError("未找到来源语境。")
        return self._resolve_context(context)

    def mark_explanation_failed(self, context_id: int) -> None:
        with self.database.transaction() as connection: self.repository.mark_ai_failed(connection,context_id)

    def explain_context(self, context_id: int, provider: DeepSeekWordExplanationProvider, *, force: bool=False) -> VocabularyContext:
        context=self.repository.get_context(context_id)
        if not context: raise ValueError("未找到来源语境。")
        context=self._resolve_context(context)
        if context.is_manual or (context.ai_status=="ready" and not force): return context
        entry=self.repository.get_entry(context.vocabulary_entry_id)
        assert entry is not None
        key=(entry.id,context.source_sentence,context.ai_prompt_version)
        with self._lock:
            if key in self._ai_inflight: return context
            self._ai_inflight.add(key)
        try:
            payload=entry.dictionary_payload if isinstance(entry.dictionary_payload,list) else []
            definitions=[]
            if payload:
                from english_typing_trainer.services.dictionary_provider import parse_dictionary_payload
                try: definitions=parse_dictionary_payload(entry.normalized_word,payload).definitions
                except Exception: definitions=[]
            result=provider.explain(word=context.source_word,lemma=entry.lemma or entry.normalized_word,
                sentence=context.source_sentence,dictionary_summary=definitions)
            with self.database.transaction() as connection: self.repository.update_explanation(connection,context_id,result)
            saved=self.repository.get_context(context_id)
            return self._resolve_context(saved) if saved is not None else context
        except Exception:
            with self.database.transaction() as connection: self.repository.mark_ai_failed(connection,context_id)
            raise
        finally:
            with self._lock: self._ai_inflight.discard(key)

    def list_entries(
        self,
        *,
        search: str = "",
        status: str = "all",
        article_id: int | None = None,
    ):
        return self.repository.list_entries(
            search=search,
            status=status,
            article_id=article_id,
        )
    def detail(self, entry_id: int):
        contexts=[self._resolve_context(context) for context in self.repository.list_contexts(entry_id)]
        return self.repository.get_entry(entry_id),contexts,self.repository.get_state(entry_id)

    def _resolve_context(self, context: VocabularyContext) -> VocabularyContext:
        if context.source_type == "dictionary":
            return _dictionary_source(context)
        if context.source_type != "built_in_course" or self._context_resolver is None:
            return context
        sentence = self._context_resolver(context)
        return replace(context, source_sentence=sentence)

    def record_attempt(self, attempt: VocabularyAttempt) -> int:
        state=self.repository.get_state(attempt.vocabulary_entry_id)
        if not state: raise ValueError("未找到学习状态。")
        now=datetime.now(); state.last_practiced_at=now
        if attempt.practice_type in {"typing","sentence_cloze"} and attempt.is_correct is not None:
            if attempt.is_correct: state.correct_attempts+=1
            else: state.incorrect_attempts+=1
        if attempt.practice_type=="typing" and attempt.is_correct:
            state.typing_completed_count+=1
            if state.typing_completed_count>=state.typing_target_count and state.status=="new": state.status="learning"
        if attempt.practice_type=="meaning_recall" and attempt.self_rating:
            days={"unknown":0,"fuzzy":1,"known":3,"familiar":7}[attempt.self_rating]
            levels={"unknown":0,"fuzzy":1,"known":2,"familiar":3}
            state.familiarity_level=levels[attempt.self_rating]
            if state.status != "mastered":
                state.status="learning" if attempt.self_rating in {"unknown","fuzzy"} else "reviewing"
                state.next_review_at=now+timedelta(days=days)
        with self.database.transaction() as connection:
            attempt_id=self.repository.save_attempt(connection,attempt); self.repository.update_state(connection,state)
        return attempt_id

    def set_mastered(self, entry_id: int, mastered: bool) -> None:
        self.set_mastered_many([entry_id], mastered)

    def set_mastered_many(self, entry_ids: list[int], mastered: bool) -> None:
        states = [self.repository.get_state(entry_id) for entry_id in dict.fromkeys(entry_ids)]
        if any(state is None for state in states):
            raise ValueError("未找到学习状态。")
        now = datetime.now()
        for state in states:
            state.status = "mastered" if mastered else "learning"
            state.mastered_at = now if mastered else None
        with self.database.transaction() as connection:
            for state in states:
                self.repository.update_state(connection, state)

    def delete(self, entry_id: int) -> None:
        self.delete_many([entry_id])

    def delete_many(self, entry_ids: list[int]) -> None:
        with self.database.transaction() as connection:
            for entry_id in dict.fromkeys(entry_ids):
                self.repository.delete_entry(connection, entry_id)

    @staticmethod
    def cloze_text(context: VocabularyContext) -> str:
        sentence=context.source_sentence; start=context.start_offset; end=context.end_offset
        if 0<=start<end<=len(sentence) and sentence[start:end]==context.source_word: return sentence[:start]+"___"+sentence[end:]
        return sentence.replace(context.source_word,"___",1)
