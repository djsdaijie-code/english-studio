from __future__ import annotations

import base64
from dataclasses import replace
import io
import json
import os
from threading import Event
from types import SimpleNamespace
from urllib.error import HTTPError
import wave

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

from english_typing_trainer.application.context import build_app_context
from english_typing_trainer.models.settings import AppSettings, ASSESS_MODEL, TEXT_TASKS
from english_typing_trainer.services.ai_services import probe_openai, speech_provider, speech_request, text_provider
from english_typing_trainer.services.credential_store import MemoryCredentialStore, create_credential_store
from english_typing_trainer.services.openai_provider import OpenAITextProvider, wave_bytes
from english_typing_trainer.services.openai_speech import OpenAISpeechProvider
from english_typing_trainer.services.translation_provider import TranslationProviderError
from english_typing_trainer.services.tts_provider import TTSProviderError
from english_typing_trainer.ui.settings_page import SettingsPage


@pytest.fixture
def ctx(tmp_path):
    app = QApplication.instance() or QApplication([])
    context = build_app_context(data_dir=tmp_path, openai_credential_store=MemoryCredentialStore("fixture-openai"),
                                credential_store=MemoryCredentialStore("legacy-text"),
                                tts_credential_store=MemoryCredentialStore("legacy-speech"))
    yield context
    app.processEvents()
    context.database.close()


def test_switch_mixed_restart_restore_and_privacy(ctx, tmp_path, monkeypatch):
    original = replace(ctx.settings_service.get_settings(), tts_speed=.8, tts_voice_id="English_radiant_girl",
                       text_routes={"lesson": ["openai", ASSESS_MODEL]}, translation_model="deepseek-v4-pro")
    page = SettingsPage(str(tmp_path))
    page.load_settings(original)
    page.all_openai.click()
    page.all_openai.click()
    switched = ctx.settings_service.save_settings(page.build_settings())
    assert switched.tts_provider == switched.speaking_provider == "openai" and not switched.auto_assess
    for task in TEXT_TASKS:
        p = text_provider(ctx, switched, task, pytest.fail)
        assert p.name == "openai"
        assert p.model == ("gpt-6-luna" if task in ("word", "daily") else "gpt-6.2-sol")
    assert switched.vocabulary_audio_preference != "dictionary"
    assert switched.tts_voice_id == original.tts_voice_id
    assert switched.translation_model == original.translation_model
    assert not any(t in str(switched) for t in ["fixture-openai", "legacy-text", "legacy-speech"])
    page.load_settings(switched)
    page.text_controls["word"][0].setCurrentIndex(0)
    page.tts_voice_combo.setCurrentIndex(1)
    assert page.build_settings().route("word") == ("deepseek", "deepseek-v4-pro")
    assert page.build_settings().route("daily")[0] == "openai"
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.Cancel)
    page.auto_assess.click()
    assert not page.build_settings().auto_assess
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.Yes)
    page.auto_assess.click()
    assert page.build_settings().auto_assess
    assert ctx.settings_service.get_settings() == switched
    page.load_settings(switched)
    page.restore_ai.click()
    assert ctx.settings_service.save_settings(page.build_settings()) == original
    assert ctx.credential_store.get() == "legacy-text" and ctx.tts_credential_store.get() == "legacy-speech"
    assert create_credential_store("openai", platform="darwin").service_name == "English Studio/OpenAI API"


def test_missing_key_does_not_use_another_provider(ctx):
    ctx.openai_credential_store.delete()
    config = AppSettings(translation_provider="openai", tts_provider="openai")
    with pytest.raises(TranslationProviderError, match="OpenAI"):
        text_provider(ctx, config, "lesson", pytest.fail)
    with pytest.raises(TTSProviderError, match="OpenAI"):
        speech_provider(ctx, speech_request(config, "Read.", 1), pytest.fail)


def response(data):
    return io.BytesIO(json.dumps({"status": "completed", "output": [
        {"type": "reasoning"}, {"type": "message", "content": [
            {"type": "output_text", "text": json.dumps(data)}]}]}).encode())


def test_responses_translation_word_proofreading_and_inline_recording():
    sent = []
    def send(req, timeout):
        assert req.full_url == "https://api.openai.com/v1/responses"
        assert req.get_header("Authorization") == "Bearer fixture"
        body = json.loads(req.data)
        assert body["store"] is False and body["text"]["format"]["type"] == "json_object"
        directive, content = body["input"]
        assert directive["role"] == "developer" and "json" in directive["content"].lower()
        assert content["role"] == "user"
        sent.append(body)
        return response(results.pop(0))
    scores = dict(score=83, fluency="连贯", pronunciation="清晰", tip="连读")
    results = [dict(translation="保存"), dict(corrected_text="Save."), dict(word="Save", lemma="save",
               part_of_speech="v.", meaning_in_context_zh="保存", simple_explanation_zh="存盘", collocation="",
               example_en="", example_zh=""), scores, dict(score=None)]
    p = OpenAITextProvider("fixture", model=ASSESS_MODEL, opener=send)
    assert p.translate("Save.", previous="Before").translation == "保存"
    assert "Before" in sent[0]["input"][1]["content"]
    assert p.proofread("Sav.").corrected_text == "Save."
    assert p.explain(word="Save", lemma="save", sentence="Save.", dictionary_summary=[]).meaning_in_context_zh == "保存"
    clip = wave_bytes(b"\1\0"*4000)
    assert p.assess("Save.", clip) == scores
    text, part = sent[-1]["input"][1]["content"]
    assert text["text"].endswith("Save.") and part["type"] == "input_audio"
    assert base64.b64decode(part["audio_url"].split(",")[1]) == clip
    with pytest.raises(TranslationProviderError, match="可靠评测"):
        p.assess("Save.", clip)


@pytest.mark.parametrize("status,code,category", [
    (401, "", "invalid_key"), (403, "", "permission"), (404, "", "model"),
    (429, "insufficient_quota", "quota"), (429, "", "rate_limit")])
def test_safe_failures(status, code, category):
    def deny(req, timeout):
        body = json.dumps(dict(error=dict(message="private text", code=code))).encode()
        raise HTTPError(req.full_url, status, "private", {}, io.BytesIO(body))
    with pytest.raises(TranslationProviderError) as err:
        OpenAITextProvider("private", model=ASSESS_MODEL, opener=deny).translate("private text")
    assert err.value.category == category and "private" not in str(err.value)


class Wire(QObject):
    connected = Signal()
    disconnected = Signal()
    errorOccurred = Signal(int)
    textMessageReceived = Signal(str)

    def __init__(self):
        super().__init__()
        self.sent = []

    def open(self, req):
        self.url = req.url().toString()
        self.auth = bytes(req.rawHeader("Authorization"))
        QTimer.singleShot(0, self.connected.emit)

    def sendTextMessage(self, raw):
        data = json.loads(raw)
        self.sent.append(data)
        if data["type"] == "session.update":
            self.textMessageReceived.emit('{"type":"session.updated"}')
            return
        for block in (b"\x01\x02", b"\x03\x04"):
            self.textMessageReceived.emit(json.dumps(dict(type="response.output_audio.delta",
                                                          delta=base64.b64encode(block).decode())))
        self.textMessageReceived.emit('{"type":"response.done","response":{"status":"completed"}}')

    def abort(self):
        self.disconnected.emit()


def test_text_only_realtime_wave_and_cache_isolation(ctx):
    wire = Wire()
    provider = OpenAISpeechProvider("fixture", socket_factory=lambda: wire)
    prefs = AppSettings(tts_provider="openai")
    request = speech_request(prefs, "Read this.", .8)
    cache = ctx.tts_service
    ref = SimpleNamespace(source_type="course", item_stable_key="one", content_version="test")
    audio = cache.get_or_generate(provider, request)
    assert wire.url == "wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1-mini"
    assert wire.auth == b"Bearer fixture"
    update, create = wire.sent
    assert update["session"]["audio"]["output"]["speed"] == .8
    assert create["response"]["input"][0]["content"] == [{"type": "input_text", "text": "Read this."}]
    assert create["response"]["audio"]["output"]["voice"] == "marin"
    with wave.open(str(audio.file_path)) as wav:
        assert wav.getframerate() == 24000 and wav.readframes(2) == b"\x01\x02\x03\x04"
    cache.get_or_generate_course(provider, request, ref)
    for alt in [replace(request, speed=1), replace(request, voice_id="cedar"),
                replace(request, model="gpt-realtime-2.1"), speech_request(AppSettings(), request.text, .8)]:
        assert not cache.get_cached(alt) and not cache.get_cached_course(ref, alt)
    assert cache.get_or_generate(provider, request) == audio
    assert cache.get_cached_course(ref, request) and len(wire.sent) == 4
    rows = ctx.database.connect().execute("SELECT provider,source_type FROM tts_audio_cache").fetchall()
    assert [tuple(row) for row in rows] == [("openai","openai")]*2
    stopped = Event()
    stopped.set()
    with pytest.raises(TTSProviderError, match="取消"):
        provider.synthesize(request, cancel_event=stopped)
    assert len(wire.sent) == 4


def test_connection_reports_independent_failures(ctx, monkeypatch):
    def tts_failure(*_):
        raise TTSProviderError("permission", "朗读授权失败")
    monkeypatch.setattr(OpenAISpeechProvider, "synthesize", tts_failure)
    monkeypatch.setattr(OpenAITextProvider, "test_connection", lambda self, with_audio=False: None)
    settings = AppSettings(translation_provider="openai", text_routes={"lesson": ["openai","gpt-6.2-sol"]})
    result = probe_openai(ctx, settings)
    assert result.count("文字") == 2 and result.count("可用") == 3
    assert "朗读授权失败" in result and "评测" in result and "fixture" not in result


def test_recording_manual_then_opt_in_and_stale_guard(ctx, monkeypatch):
    from english_typing_trainer.ui.listening_panel import ListeningPanel
    from english_typing_trainer.services.shadowing import RecordingStore
    panel = ListeningPanel()
    panel.store = RecordingStore(ctx.paths.data_dir)
    panel.key, panel.original = "one", "Try."
    fb = panel.feedback
    fb.context = ctx
    panel.show_mode("speak")
    assert fb.isHidden()
    prefs = ctx.settings_service.save_settings(AppSettings(speaking_provider="openai"))
    panel.records = panel.store.save("one", b"\1\0"*4000, 8000)
    pending = []
    pool = SimpleNamespace(start=pending.append)
    monkeypatch.setattr("english_typing_trainer.ui.speaking_feedback.QThreadPool",
                        SimpleNamespace(globalInstance=lambda: pool))
    def assess(self, sentence, audio):
        assert sentence == "Try." and b"shju" not in audio
        return dict(score=85, pronunciation="清晰", fluency="流畅", tip="连读")
    monkeypatch.setattr(OpenAITextProvider, "assess", assess)
    fb.after_save()
    assert not pending and not fb.isHidden()
    QTimer.singleShot(0, lambda: QApplication.activeModalWidget().button(QMessageBox.Cancel).click())
    fb.manual()
    assert not pending
    QTimer.singleShot(0, lambda: QApplication.activeModalWidget().button(QMessageBox.Yes).click())
    fb.manual()
    pending.pop().run()
    assert "85" in fb.score.text()
    ctx.settings_service.save_settings(replace(prefs, auto_assess=True))
    panel.records = panel.store.save("one", b"\2\0"*4000, 8000)
    fb.after_save()
    assert "85" not in fb.score.text()
    panel.records = panel.store.save("one", b"\3\0"*4000, 8000)
    fb.after_save()
    pending.pop(0).run()
    assert "85" not in fb.score.text()
    fb.choose("first")
    assert "85" in fb.score.text()
    panel.show_mode("dictate")
    pending.pop().run()
    assert fb.isHidden() and panel.store.load("one").count == 3
    panel.show_mode("speak")
    assert fb.comparison.text() == "最近 85 分"


@pytest.mark.parametrize(("before", "after", "change"), [
    (80, 96, "↑ 16 分"), (100, 0, "↓ 100 分"), (88, 88, "持平"),
])
def test_score_card_only_compares_distinct_scored_recordings(ctx, before, after, change):
    from english_typing_trainer.services.shadowing import RecordingStore
    from english_typing_trainer.ui.listening_panel import ListeningPanel
    from english_typing_trainer.ui.speaking_feedback import _fingerprint, _save

    ctx.settings_service.save_settings(AppSettings(speaking_provider="openai"))
    panel = ListeningPanel()
    panel.store = RecordingStore(ctx.paths.data_dir)
    panel.key, panel.original = "sentence", "Try again."
    fb = panel.feedback
    fb.context = ctx
    panel.show_mode("speak")
    assert fb.card.isHidden() and not fb.submit.isEnabled()

    def save_score(take, score):
        result = dict(score=score, pronunciation="清楚", fluency="自然", tip="连读 try again <img> & 练习")
        _save(take, _fingerprint(take, panel.original), result)

    panel.records = panel.store.save(panel.key, b"\1\0" * 4000, 8000)
    save_score(panel.records.latest, before)
    fb.refresh()
    assert not fb.card.isHidden() and fb.change_row.isHidden()
    assert fb.score.text() == str(before)
    panel.records = panel.store.save(panel.key, b"\2\0" * 4000, 8000)
    fb.refresh()
    assert fb.card.isHidden() and "尚未评测" in fb.status.text()
    fb.first.click()
    assert not fb.card.isHidden() and fb.change_row.isHidden()
    save_score(panel.records.latest, after)
    panel.records = RecordingStore(ctx.paths.data_dir).load(panel.key)
    fb.latest.click()
    assert fb.caption.text() == "本次得分" and fb.score.text() == str(after)
    assert fb.comparison.text() == f"首次 {before} 分" and not fb.change_row.isHidden()
    assert not fb.delta.isHidden() and fb.delta.text() == change
    assert fb.notes["pronunciation"].text() == "清楚" and fb.notes["fluency"].text() == "自然"
    assert "try again</b>" in fb.notes["tip"].text() and "<img" not in fb.notes["tip"].text()
    fb.first.click()
    assert fb.caption.text() == "首次得分" and fb.score.text() == str(before)
    assert fb.comparison.text() == f"最近 {after} 分" and fb.delta.isHidden()
    panel.records = panel.store.delete_first(panel.key, panel.records.first)
    fb.refresh()
    assert fb.latest.isChecked() and fb.change_row.isHidden() and fb.score.text() == str(after)
    old_latest = panel.records.latest
    panel.records = panel.store.save(panel.key, b"\3\0" * 4000, 8000)
    fb.refresh()
    assert panel.records.shared and fb.card.isHidden() and fb.first.isEnabled()
    assert not old_latest.path.with_suffix(".feedback.json").exists()
    save_score(panel.records.first, 72)
    fb.refresh()
    assert fb.change_row.isHidden() and fb.score.text() == "72"
    panel.records = panel.store.save(panel.key, b"\4\0" * 4000, 8000)
    save_score(panel.records.latest, 79)
    fb.refresh()
    assert fb.comparison.text() == "首次 72 分" and fb.delta.text() == "↑ 7 分"
    panel.original = "Changed text."
    fb.refresh()
    assert fb.card.isHidden() and not fb.score.text() and not fb.jobs


def test_realtime_failure_does_not_retry_or_cache(ctx):
    class Denied(Wire):
        def sendTextMessage(self, raw):
            self.sent.append(raw)
            self.textMessageReceived.emit(json.dumps({"type":"error", "error":{
                "message":"private fixture", "code":"insufficient_quota"}}))

    socket = Denied()
    provider = OpenAISpeechProvider("fixture", socket_factory=lambda: socket, timeout=1)
    request = speech_request(AppSettings(tts_provider="openai"), "Test.", 1.0)
    with pytest.raises(TTSProviderError) as error:
        ctx.tts_service.get_or_generate(provider, request)
    assert error.value.category == "quota" and "fixture" not in str(error.value)
    assert len(socket.sent) == 1 and not ctx.tts_service.get_cached(request)


def test_saved_profile_survives_new_context_without_resetting_old_choices(tmp_path):
    first = build_app_context(data_dir=tmp_path)
    original = first.settings_service.get_settings()
    choices = replace(original, tts_model="speech-2.8-turbo", translation_model="deepseek-v4-pro",
                      openai_voice="cedar", vocabulary_audio_preference="minimax")
    first.settings_service.save_settings(choices)
    app = QApplication.instance() or QApplication([])
    page = SettingsPage(str(tmp_path))
    page.load_settings(choices)
    page.all_openai.click()
    switched = first.settings_service.save_settings(page.build_settings())
    first.database.close()
    second = build_app_context(data_dir=tmp_path)
    try:
        assert second.settings_service.get_settings() == switched
        page.load_settings(second.settings_service.get_settings())
        page.restore_ai.click()
        assert second.settings_service.save_settings(page.build_settings()) == choices
    finally:
        second.database.close()
        app.processEvents()


def test_openai_key_management_and_explicit_probe(ctx, monkeypatch):
    from english_typing_trainer.ui.main_window import MainWindow
    w = MainWindow(ctx)
    p = w.settings_page
    w.show()
    calls = []
    try:
        monkeypatch.setattr(QMessageBox, "information", lambda *_: None)
        monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.Cancel)
        monkeypatch.setattr(w, "_run_settings_task", lambda button, op, name: calls.append(name))
        w._show_settings()
        p.tabs[3].click()
        p._key_controls["OpenAI"].click()
        p.openai_input.setText("fixture-example-5678")
        assert p.pending_key() and "example" not in p.openai_input.displayText()
        p.save_openai_key_button.click()
        assert ctx.openai_credential_store.get() == "fixture-example-5678"
        assert "example" not in p.openai_status.text() and p.openai_status.text().endswith("5678")
        p.test_openai_button.click()
        assert not calls
        monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.Yes)
        p.test_openai_button.click()
        assert calls == ["OpenAI"]
        p.delete_openai_key_button.click()
        assert ctx.openai_credential_store.get() is None
        assert ctx.credential_store.get() == "legacy-text" and ctx.tts_credential_store.get() == "legacy-speech"
        p.cancel_button.click()
        assert "fixture-example" not in str(ctx.settings_service.get_settings())
    finally:
        w.close()


def test_restore_does_not_resume_auto_assessment_without_consent(ctx, monkeypatch):
    p = SettingsPage(str(ctx.paths.data_dir))
    p.load_settings(AppSettings(speaking_provider="openai", auto_assess=True))
    p.all_openai.click()
    p.auto_assess.click()
    assert not p.build_settings().auto_assess
    answers = []
    def decline(*args):
        answers.append(args[1])
        return QMessageBox.Cancel
    monkeypatch.setattr(QMessageBox, "question", decline)
    p.restore_ai.click()
    assert answers and not p.build_settings().auto_assess


def test_full_profile_routes_cached_and_uncached_text_with_no_legacy_key_access(ctx, monkeypatch):
    from english_typing_trainer.services.translation_provider import DeepSeekTranslationProvider

    def deny():
        pytest.fail("Unexpected access to legacy credentials")
    monkeypatch.setattr(ctx.credential_store, "get", deny)
    monkeypatch.setattr(ctx.tts_credential_store, "get", deny)
    page = SettingsPage(str(ctx.paths.data_dir))
    page.all_openai.click()
    config = page.build_settings()
    calls = []
    def offline(req, timeout):
        calls.append(json.loads(req.data))
        return response({"translation": "保留原文。", "key_expressions": []})
    service = ctx.translation_service
    for task in TEXT_TASKS:
        provider = text_provider(ctx, config, task, DeepSeekTranslationProvider, opener=offline)
        sentence = SimpleNamespace(sentence_hash="isolated-"+task, normalized_text="Keep the text.")
        assert service.prepare(sentence, provider=provider.name, model=provider.model).should_request
        result = service.request(provider, sentence)
        item = service.complete(sentence.sentence_hash, result, provider=provider.name, model=provider.model)
        assert item.provider == "openai" and item.model == calls[-1]["model"]
        service.edit(sentence.sentence_hash, "手工修订", [])
        decision = service.prepare(sentence, provider="deepseek", model="deepseek-v4-flash")
        assert not decision.should_request and decision.cached.chinese_translation == "手工修订"
    assert len(calls) == len(TEXT_TASKS)
    assert speech_provider(ctx, speech_request(config, "Hello.", 1)).name == "openai"
