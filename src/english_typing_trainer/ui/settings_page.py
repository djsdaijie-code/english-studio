from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QScrollArea, QSizeGrip, QSizePolicy, QStackedWidget,
    QVBoxLayout, QWidget,
)

from english_typing_trainer import __version__
from english_typing_trainer.branding import APP_NAME
from english_typing_trainer.models.settings import (AppSettings, OPENAI_TEXT_MODELS, OPENAI_VOICES,
                                                  REALTIME_MODELS, TEXT_TASKS, recommended_model)
from english_typing_trainer.services.credential_store import credential_storage_label
from english_typing_trainer.ui.controls import ChoiceBox, DecimalField, IntegerField, SettingSwitch


def _label(text, name, wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setObjectName(name)
    widget.setWordWrap(wrap)
    if wrap:
        widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return widget


def _button(text):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.setCursor(Qt.PointingHandCursor)
    return button


def _choice(options, width=166):
    field = ChoiceBox()
    field.setProperty("quietArrow", True)
    for label, value in options:
        field.addItem(label, value)
    field.setFixedWidth(width)
    return field


def _values(values, suffix=""):
    return _choice([(f"{v}{suffix}", v) for v in values])


def _number(field, low, high):
    field.setRange(low, high)
    field.setAlignment(Qt.AlignCenter)
    field.setFixedWidth(166)
    field.setProperty("centerSteps", True)
    return field


class _Section(QScrollArea):
    def __init__(self, row_padding=9):
        super().__init__()
        self.row_padding = row_padding
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setObjectName("PreferencesScroll")
        content = QWidget()
        content.setObjectName("PreferencesBody")
        self.body = QVBoxLayout(content)
        self.body.setAlignment(Qt.AlignTop)
        self.body.setContentsMargins(2, 8, 5, 8)
        self.body.setSpacing(0)
        self.setWidget(content)

    def group(self, name):
        if self.body.count():
            self.body.addSpacing(9)
            line = QFrame()
            line.setFixedHeight(1)
            line.setObjectName("PreferencesLine")
            self.body.addWidget(line)
            self.body.addSpacing(6)
        heading = _label(name, "PreferencesGroup")
        heading.setFixedHeight(34)
        self.body.addWidget(heading)

    def row(self, title, control, hint="", *, extra=None):
        layout = QHBoxLayout()
        layout.setContentsMargins(0, self.row_padding, 0, self.row_padding)
        layout.setSpacing(9)
        labels = QVBoxLayout()
        labels.setSpacing(1)
        name = _label(title, "PreferencesName")
        labels.addWidget(name)
        if isinstance(hint, QLabel):
            labels.addWidget(hint)
        elif hint:
            labels.addWidget(_label(hint, "PreferencesHint", True))
        layout.addLayout(labels, 1)
        if extra:
            layout.addWidget(extra)
        if isinstance(control, SettingSwitch):
            control.setFixedSize(52, 36)
        if not isinstance(control, QAbstractButton) or isinstance(control, SettingSwitch):
            control.setAccessibleName(title)
            name.setBuddy(control)
        layout.addWidget(control)
        self.body.addLayout(layout)

    def note(self, text):
        self.body.addWidget(_label(text, "PreferencesHint", True))


class SettingsPage(QWidget):
    """One unsaved draft shared by the five categories. Credentials stay separate."""
    cancel_requested = Signal()
    close_requested = Signal()
    categories = ("通用", "打字练习", "单词复习", "AI 服务", "数据管理")

    def __init__(self, data_dir: str, parent=None):
        super().__init__(parent)
        self.setObjectName("Preferences")
        self.setAttribute(Qt.WA_StyledBackground)
        self._baseline = AppSettings()
        self._loaded = {}
        self._loading = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 14, 24, 17)
        layout.setSpacing(0)
        self.header = QFrame()
        self.header.setObjectName("PreferencesHeader")
        top = QHBoxLayout(self.header)
        top.setContentsMargins(0, 0, 0, 0)
        title = _label("设置", "PreferencesTitle")
        title.setAttribute(Qt.WA_TransparentForMouseEvents)
        top.addWidget(title, 1)
        self.close_button = _button("×")
        self.close_button.setObjectName("PreferencesClose")
        self.close_button.setAccessibleName("关闭设置")
        self.close_button.setFixedSize(38, 38)
        self.close_button.clicked.connect(self.close_requested.emit)
        top.addWidget(self.close_button)
        layout.addWidget(self.header)
        layout.addSpacing(9)
        tabs = QHBoxLayout()
        tabs.setSpacing(0)
        self.group = QButtonGroup(self)
        self.tabs = []
        self.pages = QStackedWidget()
        self.pages.setObjectName("PreferencesStack")
        for index, text in enumerate(self.categories):
            if index:
                tabs.addStretch(1)
            tab = _button(text)
            tab.setObjectName("PreferencesTab")
            tab.setCheckable(True)
            self.group.addButton(tab, index)
            self.tabs.append(tab)
            tabs.addWidget(tab)
            self.pages.addWidget(_Section(4 if index == 3 else 9))
        self.tabs[0].setChecked(True)
        self.group.idClicked.connect(self.pages.setCurrentIndex)
        self.group.idClicked.connect(lambda i: self.tabs[i].setFocus(Qt.OtherFocusReason))
        layout.addLayout(tabs)
        self._rule(layout)
        layout.addWidget(self.pages, 1)
        self._general(self.pages.widget(0))
        self._practice(self.pages.widget(1))
        self._vocabulary(self.pages.widget(2))
        self._services(self.pages.widget(3))
        self._data(self.pages.widget(4), data_dir)
        self._rule(layout)
        footer = QHBoxLayout()
        footer.setSpacing(12)
        footer.setContentsMargins(0, 14, 0, 0)
        self.status_label = _label("", "PreferencesHint", True)
        footer.addWidget(self.status_label, 1)
        self.cancel_button = _button("取消")
        self.cancel_button.setObjectName("PreferencesCancel")
        self.cancel_button.clicked.connect(self.cancel_requested.emit)
        self.save_button = _button("保存")
        self.save_button.setProperty("variant", "primary")
        for button in (self.cancel_button, self.save_button):
            button.setFixedSize(108, 42)
            footer.addWidget(button)
        layout.addLayout(footer)

        self.fields = {
            "theme": self.theme_combo, "font_size": self.font_size_spin,
            "reduce_motion": self.reduce_motion_checkbox,
            "daily_learning_goal_minutes": self.daily_goal_combo,
            "learning_idle_timeout_seconds": self.learning_idle_combo,
            "checkin_animation_enabled": self.checkin_animation_checkbox,
            "health_reminders_enabled": self.health_reminders_checkbox,
            "case_sensitive": self.case_sensitive_checkbox,
            "show_live_stats": self.live_stats_checkbox,
            "show_translation_after_sentence": self.show_translation_checkbox,
            "section_target_characters": self.section_target_combo,
            "idle_pause_seconds": self.idle_pause_combo,
            "target_wpm": self.target_wpm_spin, "target_accuracy": self.target_accuracy_spin,
            "fsrs_desired_retention": self.fsrs_retention_combo,
            "fsrs_new_cards_per_day": self.fsrs_new_cards_combo,
            "vocabulary_typing_count": self.vocabulary_typing_combo,
            "vocabulary_auto_enrich": self.vocabulary_auto_checkbox,
            "review_auto_gloss": self.review_gloss_checkbox,
            "vocabulary_audio_preference": self.audio_preference,
            "translation_auto_on_demand": self.translation_auto_checkbox,
            "tts_speed": self.tts_speed_combo,
        }
        for field in self.fields.values():
            if isinstance(field, ChoiceBox):
                field.currentIndexChanged.connect(self._mark_dirty)
            elif isinstance(field, SettingSwitch):
                field.toggled.connect(self._mark_dirty)
            else:
                field.valueChanged.connect(self._mark_dirty)
        self.load_settings(self._baseline)

    @staticmethod
    def _rule(layout):
        line = QFrame()
        line.setObjectName("PreferencesLine")
        line.setFixedHeight(1)
        layout.addWidget(line)

    @property
    def scroll_area(self):
        return self.pages.currentWidget()

    def _general(self, section):
        section.group("外观")
        self.theme_combo = _choice([("浅色", "light"), ("深色", "dark"), ("跟随系统", "system")])
        self.font_size_spin = _number(IntegerField(), 12, 36)
        self.reduce_motion_checkbox = SettingSwitch("")
        section.row("主题", self.theme_combo)
        section.row("字体大小", self.font_size_spin)
        section.row("减少动画", self.reduce_motion_checkbox)
        section.group("学习与计时")
        self.daily_goal_combo = _values((15, 30, 45, 60), " 分钟")
        self.learning_idle_combo = _values((60, 90, 120), " 秒")
        self.checkin_animation_checkbox = SettingSwitch("")
        self.health_reminders_checkbox = SettingSwitch("")
        section.row("每日学习目标", self.daily_goal_combo, "学满 15 分钟自动打卡")
        section.row("空闲停止计时", self.learning_idle_combo)
        section.row("打卡动画", self.checkin_animation_checkbox)
        section.row("休息提醒", self.health_reminders_checkbox)
        self.health_reminders_checkbox.setToolTip("当天累计学习 120、180、240 分钟时提醒休息")

    def _practice(self, section):
        section.group("输入与反馈")
        self.case_sensitive_checkbox = SettingSwitch("")
        self.live_stats_checkbox = SettingSwitch("")
        self.show_translation_checkbox = SettingSwitch("")
        self.section_target_combo = _values((300, 500, 800, 1000), " 字")
        self.idle_pause_combo = _choice([("关闭", 0)] + [(f"{v} 秒", v) for v in (2, 3, 5, 10)])
        section.row("区分大小写", self.case_sensitive_checkbox)
        section.row("显示实时统计", self.live_stats_checkbox)
        section.row("句后显示翻译", self.show_translation_checkbox)
        section.row("手动分段字数", self.section_target_combo, "仅在文章菜单中选择重新分段时使用")
        section.row("打字无输入暂停", self.idle_pause_combo, "停止计算打字速度，继续输入时恢复")
        section.group("练习目标")
        self.target_wpm_spin = _number(IntegerField(), 10, 300)
        self.target_accuracy_spin = _number(DecimalField(), 50.0, 100.0)
        self.target_accuracy_spin.setDecimals(1)
        self.target_accuracy_spin.setSuffix(" %")
        self.target_accuracy_spin.setSingleStep(0.5)
        section.row("目标速度（WPM）", self.target_wpm_spin)
        section.row("目标正确率", self.target_accuracy_spin)

    def _vocabulary(self, section):
        section.group("复习安排")
        self.fsrs_new_cards_combo = _values((10, 20, 30), " 个")
        self.fsrs_retention_combo = _choice([("85%", .85), ("90%（推荐）", .90), ("93%", .93)])
        self.vocabulary_typing_combo = _values((3, 5, 10), " 次")
        section.row("每日新词上限", self.fsrs_new_cards_combo)
        section.row("期望记忆保持率", self.fsrs_retention_combo, "保持率越高，复习通常越频繁")
        section.row("单词跟打次数", self.vocabulary_typing_combo, "用于生词本的自由练习")
        section.group("释义与发音")
        self.vocabulary_auto_checkbox = SettingSwitch("")
        self.review_gloss_checkbox = SettingSwitch("")
        # The legacy "minimax" value means bypass dictionary audio. The reader is chosen separately.
        self.audio_preference = _choice([("词典优先", "dictionary"), ("仅用所选语音", "minimax")])
        section.row("收藏后自动获取讲解", self.vocabulary_auto_checkbox, "查词典，缺少中文时按原句补义")
        section.row("复习时补充释义", self.review_gloss_checkbox, "优先使用本地释义，缺少时再请求所选服务")
        section.row("发音优先级", self.audio_preference, "词典优先时，缺少音频会使用所选朗读服务")
        section.body.addSpacing(10)
        section.note("在线补义会将单词及所在英文原句发给所选服务。补义和在线语音可能产生费用。")

    def _keys(self, section, service):
        state = _label("尚未读取", "PreferencesHint")
        manage = _button("管理密钥")
        manage.setCheckable(True)
        test = _button("测试连接")
        section.row(service + " 密钥", test, state, extra=manage)
        panel = QFrame()
        panel.setObjectName("PreferencesKey")
        box = QHBoxLayout(panel)
        box.setContentsMargins(0, 3, 0, 6)
        key = QLineEdit()
        key.setEchoMode(QLineEdit.Password)
        key.setAccessibleName(service + " API 密钥")
        key.setPlaceholderText(f"输入新的 {service} 密钥")
        key.textChanged.connect(self._mark_dirty)
        save = _button("保存密钥")
        delete = _button("删除密钥")
        box.addWidget(key, 1)
        box.addWidget(save)
        box.addWidget(delete)
        section.body.addWidget(panel)
        panel.hide()
        manage.toggled.connect(panel.setVisible)
        manage.toggled.connect(lambda visible: key.setFocus() if visible else None)
        self._key_controls[service] = manage
        return state, key, save, delete, test


    def _services(self, section):
        self._key_controls = {}
        self.all_openai = _button("全部使用 OpenAI")
        self.all_openai.setProperty("variant", "primary")
        self.restore_ai = _button("恢复原有配置")
        self.all_openai.clicked.connect(self._use_openai)
        self.restore_ai.clicked.connect(self._restore_services)
        section.row("服务方案", self.all_openai, extra=self.restore_ai)
        section.note("一份 OpenAI 密钥可用于所有项目。切换后点保存生效，不会自动改用其他付费服务。")
        section.group("文字服务")
        self.text_controls = {}
        for task, title in TEXT_TASKS.items():
            provider = _choice([("DeepSeek", "deepseek"), ("OpenAI", "openai")], 122)
            model = _choice([], 184)
            provider.setAccessibleName(title + "服务商")
            self.text_controls[task] = (provider, model)
            provider.currentIndexChanged.connect(lambda _, key=task: self._text_changed(key))
            model.currentIndexChanged.connect(self._mark_dirty)
            section.row(title, model, extra=provider)
        self.translation_model_combo = self.text_controls["daily"][1]
        self.translation_auto_checkbox = SettingSwitch("")
        section.row("按需自动翻译当前句", self.translation_auto_checkbox)

        section.group("语音朗读")
        self.reader = _choice([("MiniMax", "minimax"), ("OpenAI", "openai")], 122)
        self.tts_model_combo = _choice([], 184)
        self.tts_voice_combo = _choice([], 184)
        self.tts_speed_combo = _choice([(f"{v}×", v) for v in (.8, 1.0, 1.2)], 184)
        self.preview_voice_button = _button("试听")
        section.row("服务商与模型", self.tts_model_combo, extra=self.reader)
        section.row("音色", self.tts_voice_combo, "AI 合成语音，试听可能产生费用", extra=self.preview_voice_button)
        section.row("默认语速", self.tts_speed_combo)
        self.reader.currentIndexChanged.connect(self._reader_changed)
        self.tts_model_combo.currentIndexChanged.connect(self._mark_dirty)
        self.tts_voice_combo.currentIndexChanged.connect(self._mark_dirty)
        self.tts_cache_label = _label("", "PreferencesHint")
        self.clear_tts_cache_button = _button("清理缓存")
        section.row("语音缓存", self.clear_tts_cache_button, self.tts_cache_label)

        section.group("口语评测")
        self.assessor = _choice([("关闭", "off"), ("OpenAI · GPT-6.3 Astra", "openai")], 228)
        self.auto_assess = SettingSwitch("")
        section.row("跟读评测", self.assessor, "可单独评测首次或最近录音")
        section.row("录音后自动评测", self.auto_assess, "每次录音保存后将本次录音和目标句发给 OpenAI，可能产生费用。")
        self.assessor.currentIndexChanged.connect(self._assessor_changed)
        self.auto_assess.toggled.connect(self._confirm_auto)

        section.group("服务密钥")
        section.note(f"密钥单独存入{credential_storage_label()}，保存或删除立即生效。测试使用已保存的密钥，可能产生费用。")
        (self.openai_status, self.openai_input, self.save_openai_key_button,
         self.delete_openai_key_button, self.test_openai_button) = self._keys(section, "OpenAI")
        (self.api_key_status, self.api_key_input, self.save_api_key_button, self.delete_api_key_button,
         self.test_api_button) = self._keys(section, "DeepSeek")
        (self.tts_api_key_status, self.tts_api_key_input, self.save_tts_key_button,
         self.delete_tts_key_button, self.test_tts_button) = self._keys(section, "MiniMax")
        self.key_menus = [self._key_controls[name] for name in ("DeepSeek", "MiniMax", "OpenAI")]
        section.note("OpenAI 测试分别验证文字、朗读和评测。赠送额度用完后可能扣除购买余额。")

    @staticmethod
    def _select(combo, value, choices=None):
        if choices is not None:
            combo.clear()
            for label, code in choices:
                combo.addItem(label, code)
        if combo.findData(value) == -1:
            combo.addItem(str(value), value)
        combo.setCurrentIndex(combo.findData(value))

    def _text_changed(self, task):
        if self._loading:
            return
        supplier, model = self.text_controls[task]
        name = supplier.currentData()
        default = recommended_model(task) if name == "openai" else self._ai_base.translation_model
        self._load_text(task, name, self._models[task].get(name, default))

    def _load_text(self, task, name, value):
        provider, model = self.text_controls[task]
        models = OPENAI_TEXT_MODELS if name == "openai" else (
            ("V4 Flash", "deepseek-v4-flash"), ("V4 Pro", "deepseek-v4-pro"))
        if model.currentData() and task in self._active:
            self._models[task][self._active[task]] = model.currentData()
        self._active[task] = name
        self._select(provider, name)
        self._select(model, value, models)

    def _reader_changed(self):
        if not self._loading:
            self._load_reader(self.reader.currentData())

    def _load_reader(self, name):
        if "reader" in self._active:
            self._voices[self._active["reader"]] = (self.tts_model_combo.currentData(), self.tts_voice_combo.currentData())
        self._active["reader"] = name
        self._select(self.reader, name)
        model, voice = self._voices[name]
        if name == "openai":
            models = [(v.replace("gpt-realtime-", "Realtime "), v) for v in REALTIME_MODELS]
            voices = [(v.title(), v) for v in OPENAI_VOICES]
        else:
            models = [("Speech-2.8-HD", "speech-2.8-hd"), ("Speech-2.8-Turbo", "speech-2.8-turbo")]
            voices = [("英语 · 表现力旁白", "English_expressive_narrator"),
                      ("英语 · 磁性男声", "English_magnetic_voiced_man"), ("英语 · 明亮女声", "English_radiant_girl")]
        self._select(self.tts_model_combo, model, models)
        self._select(self.tts_voice_combo, voice, voices)

    def _assessor_changed(self):
        enabled = self.assessor.currentData() == "openai"
        self.auto_assess.setEnabled(enabled)
        if not enabled:
            self.auto_assess.setChecked(False)
        self._mark_dirty()

    def _confirm_auto(self, enabled):
        if enabled and not self._loading:
            if QMessageBox.question(self, "开启录音后自动评测",
                    "每次跟读成功保存后，将自动发送这段录音和目标句给 OpenAI 评测。可能产生费用。"
                    "已有录音不会批量发送。确认开启吗？", QMessageBox.Yes | QMessageBox.Cancel,
                    QMessageBox.Cancel) != QMessageBox.Yes:
                self.auto_assess.setChecked(False)
        self._mark_dirty()

    def _load_ai(self, settings):
        self._ai_base = settings
        self._active = {}
        self._models = {k: {} for k in TEXT_TASKS}
        self._voices = {"minimax": (settings.tts_model, settings.tts_voice_id),
                        "openai": (settings.openai_tts_model, settings.openai_voice)}
        for task in TEXT_TASKS:
            self._load_text(task, *settings.route(task))
        self._load_reader(settings.tts_provider)
        self._select(self.assessor, settings.speaking_provider)
        self.auto_assess.setChecked(settings.auto_assess and settings.speaking_provider == "openai")
        self._assessor_changed()
        self.restore_ai.setEnabled(bool(settings.previous_ai))

    def _ai_values(self):
        routes = {k: [a.currentData(), b.currentData()] for k, (a, b) in self.text_controls.items()}
        values = dict(self._voices)
        reader = self.reader.currentData()
        values[reader] = (self.tts_model_combo.currentData(), self.tts_voice_combo.currentData())
        base = self._ai_base
        provider, model = routes["daily"]
        if all(list(base.route(task)) == route for task, route in routes.items()):
            routes = base.text_routes
        return dict(text_routes=routes, previous_ai=base.previous_ai, translation_provider=provider,
                    translation_model=model if provider == "deepseek" else base.translation_model,
                    openai_model=model if provider == "openai" else base.openai_model,
                    tts_provider=reader, tts_model=values["minimax"][0], tts_voice_id=values["minimax"][1],
                    openai_tts_model=values["openai"][0], openai_voice=values["openai"][1],
                    speaking_provider=self.assessor.currentData(), auto_assess=self.auto_assess.isChecked())

    def _use_openai(self):
        current = self._ai_values()
        previous = current.pop("previous_ai")
        if not previous:
            previous = dict(current, vocabulary_audio_preference=self.audio_preference.currentData(),
                            tts_speed=self.tts_speed_combo.currentData())
        current.update(translation_provider="openai", tts_provider="openai",
                       text_routes={k: ["openai", recommended_model(k)] for k in TEXT_TASKS},
                       speaking_provider="openai", previous_ai=previous)
        self._switch_ai(current, "minimax", self.tts_speed_combo.currentData())

    def _restore_services(self):
        previous = self._ai_base.previous_ai
        allowed = self._ai_values().keys() - {"previous_ai"}
        updates = {k: previous[k] for k in allowed if k in previous}
        updates["previous_ai"] = {}
        self._switch_ai(updates, previous.get("vocabulary_audio_preference", "dictionary"), previous.get("tts_speed", 1.0))

    def _switch_ai(self, updates, preference, speed):
        # Restoring an older profile must not silently resume audio sharing after the user opted out.
        reconfirm = updates.get("auto_assess") and not self.auto_assess.isChecked()
        if reconfirm:
            updates["auto_assess"] = False
        self._loading = True
        try:
            self._load_ai(replace(self._baseline, **updates))
            self._select(self.audio_preference, preference)
            self._select(self.tts_speed_combo, speed)
        finally:
            self._loading = False
        if reconfirm:
            self.auto_assess.setChecked(True)
        self._mark_dirty()

    def _data(self, section, data_dir):
        section.group("本机数据")
        self.data_dir_label = _label(data_dir, "PreferencesHint", True)
        self.data_dir_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.open_data_dir_button = _button("打开目录")
        section.row("数据目录", self.open_data_dir_button, self.data_dir_label)
        self.backup_database_button = _button("创建备份")
        self.restore_database_button = _button("选择备份…")
        self.export_diagnostics_button = _button("导出日志")
        self.about_button = _button(f"关于{APP_NAME}")
        section.row("备份数据库", self.backup_database_button, "保存当前学习记录和设置的副本")
        section.row("恢复数据库", self.restore_database_button, "确认后替换当前数据库，操作前自动备份")
        self.backup_hint = _label(f"备份和诊断文件均不包含 {credential_storage_label()}中的 API 密钥。", "PreferencesHint", True)
        section.body.addSpacing(8)
        section.body.addWidget(self.backup_hint)
        section.group("诊断与版本")
        section.row("导出诊断日志", self.export_diagnostics_button, "选择保存位置，仅导出到本机")
        section.row(f"{APP_NAME}版本", self.about_button, __version__)

    def set_api_key_status(self, masked_value):
        self.api_key_status.setText(masked_value)

    def set_tts_api_key_status(self, masked_value):
        self.tts_api_key_status.setText(masked_value)

    def set_tts_cache_stats(self, file_count, size_bytes):
        if size_bytes >= 1024 * 1024:
            size = f"{size_bytes / (1024*1024):.1f} MB"
        elif size_bytes >= 1024:
            size = f"{size_bytes / 1024:.1f} KB"
        else:
            size = f"{size_bytes} B"
        self.tts_cache_label.setText(f"{file_count} 个文件 · {size}")

    def _values(self):
        return {
            key: field.currentData() if isinstance(field, ChoiceBox)
            else field.isChecked() if isinstance(field, SettingSwitch) else field.value()
            for key, field in self.fields.items()
        } | self._ai_values()

    def load_settings(self, settings: AppSettings) -> None:
        self._loading = True
        self._baseline = replace(settings)
        self._load_ai(settings)
        for key, field in self.fields.items():
            value = getattr(settings, key)
            if isinstance(field, ChoiceBox):
                index = field.findData(value)
                if index < 0:
                    field.addItem(str(value), value)
                    index = field.count() - 1
                field.setCurrentIndex(index)
            elif isinstance(field, SettingSwitch):
                field.setChecked(value)
            else:
                field.setValue(value)
        self._loaded = self._values()
        self._loading = False
        self._mark_dirty()

    def build_settings(self) -> AppSettings:
        edits = {key: val for key, val in self._values().items() if val != self._loaded[key]}
        return replace(self._baseline, **edits)

    def pending_key(self):
        return bool(self.api_key_input.text() or self.tts_api_key_input.text() or self.openai_input.text())

    def reset_keys(self):
        for field in (self.api_key_input, self.tts_api_key_input, self.openai_input):
            field.clear()
        for menu in self.key_menus:
            menu.setChecked(False)

    def dirty(self):
        return self.pending_key() or self._values() != self._loaded

    def _mark_dirty(self, *_):
        if not self._loading:
            self.status_label.setText("密钥须单独保存" if self.pending_key() else "有未保存的修改" if self.dirty() else "")

class SettingsDialog(QDialog):
    """Non-blocking window modal dialog. Keep the active study page in its stack."""

    def __init__(self, page, owner):
        super().__init__(owner, Qt.Dialog | Qt.FramelessWindowHint)
        self.setWindowTitle("设置")
        self.setWindowModality(Qt.WindowModal)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMinimumSize(520, 340)
        self.resize(680, 686)
        self.page = page
        self._drag = None
        self.shade = QWidget(owner)
        self.shade.setAttribute(Qt.WA_StyledBackground)
        self.shade.setStyleSheet("background:rgba(12, 19, 23, 113);")
        self.shade.hide()
        owner.installEventFilter(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(page)
        self.grip = QSizeGrip(self)
        self.grip.setFixedSize(17, 17)
        self.grip.setStyleSheet("background: transparent;")
        self.grip.setToolTip("拖动调整大小")
        page.header.installEventFilter(self)
        page.close_requested.connect(self.reject)
        page.cancel_requested.connect(self.discard)
        self.finished.connect(self._cleanup)

    def present(self):
        owner = self.parentWidget()
        self.page.reset_keys()
        self.page.tabs[0].click()
        for i in range(self.page.pages.count()):
            self.page.pages.widget(i).verticalScrollBar().setValue(0)
        bounds = owner.screen().availableGeometry()
        self.resize(min(self.width(), bounds.width()-24, owner.width()-24),
                    min(self.height(), bounds.height()-24, owner.height()-24))
        center = owner.mapToGlobal(owner.rect().center())
        x = min(center.x()-self.width()//2, bounds.right()+1-self.width())
        y = min(center.y()-self.height()//2, bounds.bottom()+1-self.height())
        self.move(max(bounds.left(), x), max(bounds.top(), y))
        self.shade.setGeometry(owner.rect())
        self.shade.show()
        self.shade.raise_()
        self.show()
        self.page.tabs[0].setFocus(Qt.OtherFocusReason)

    def eventFilter(self, obj, event):
        if obj is self.parentWidget() and event.type() == QEvent.Resize and self.isVisible():
            self.shade.setGeometry(obj.rect())
        if obj is self.page.header:
            if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                self._drag = event.globalPosition().toPoint() - self.pos()
                return True
            if event.type() == QEvent.MouseMove and self._drag is not None and event.buttons() & Qt.LeftButton:
                self.move(event.globalPosition().toPoint() - self._drag)
                return True
            if event.type() == QEvent.MouseButtonRelease:
                self._drag = None
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.grip.move(self.width()-21, self.height()-21)
        self.grip.raise_()

    def done(self, result):
        return_to_owner = self.isActiveWindow()
        super().done(result)
        if return_to_owner and self.parentWidget().isVisible():
            self.parentWidget().activateWindow()

    def reject(self):
        if self.page.dirty():
            confirm = QMessageBox.question(
                self, "放弃修改？", "还有未保存的修改。要放弃这些修改并关闭设置吗？",
                QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel,
            )
            if confirm != QMessageBox.Discard:
                return
        self.discard()

    def discard(self):
        self.page.load_settings(self.page._baseline)
        super().reject()

    def _cleanup(self):
        self.shade.hide()
        self.page.reset_keys()
