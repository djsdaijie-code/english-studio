from __future__ import annotations

import json

from english_typing_trainer.database.manager import DatabaseManager
from english_typing_trainer.database.repositories import PracticeSetRepository
from english_typing_trainer.models.vocabulary import PracticeSet, PracticeSetItem


class SavedSentenceService:
    """One persistent practice set per sentence, including after re-favoriting."""

    def __init__(self, database: DatabaseManager) -> None:
        self.database = database
        self.repository = PracticeSetRepository(database.connect)

    def list_sentences(self) -> list[PracticeSet]:
        return self.repository.list_sets(practice_mode="saved_sentence")

    def save(self, text: str, translation: str = "") -> bool:
        text = text.strip()
        translation = translation.strip()
        if not text:
            raise ValueError("请先选择要收藏的句子。")
        with self.database.transaction() as connection:
            row = connection.execute(
                """SELECT id, is_deleted, configuration_json FROM practice_sets
                   WHERE practice_mode='saved_sentence' AND generated_text=?""",
                (text,),
            ).fetchone()
            if row:
                config = json.loads(row["configuration_json"] or "{}")
                if translation and not config.get("translation"):
                    config["translation"] = translation
                    connection.execute(
                        "UPDATE practice_sets SET configuration_json=? WHERE id=?",
                        (json.dumps(config, ensure_ascii=False), row["id"]),
                    )
                if row["is_deleted"]:
                    connection.execute("UPDATE practice_sets SET is_deleted=0 WHERE id=?", (row["id"],))
                return bool(row["is_deleted"])

            title = " ".join(text.split())
            sentence = PracticeSet(
                title=title[:42] + ("…" if len(title) > 42 else ""),
                practice_mode="saved_sentence",
                source_type="dictionary",
                generated_text=text,
                item_count=1,
                configuration={"translation": translation},
            )
            item = PracticeSetItem(practice_set_id=0, item_type="sentence", item_value=text)
            self.repository.create_set(connection, sentence, [item])
            return True

    def remove(self, sentence_id: int) -> None:
        with self.database.transaction() as connection:
            sentence = self.repository.get_set(sentence_id)
            if not sentence or sentence.practice_mode != "saved_sentence":
                raise ValueError("未找到收藏句子。")
            self.repository.soft_delete(connection, sentence_id)
