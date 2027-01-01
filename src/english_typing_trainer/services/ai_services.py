"""Resolve a feature once, before touching any service's credentials."""
from dataclasses import replace

from ..models.settings import ASSESS_MODEL, TEXT_TASKS
from ..models.tts import TTSRequest
from .openai_provider import OpenAITextProvider
from .openai_speech import OpenAISpeechProvider
from .translation_provider import TranslationProviderError
from .tts_provider import MiniMaxTTSProvider, TTSProviderError


def text_provider(context, settings, task, legacy, **options):
    provider, model = settings.route(task)
    if provider == "openai":
        options["timeout"] = max(options.get("timeout", 0), 60 if task == "proofread" else 35)
        return OpenAITextProvider(context.openai_credential_store.get() or "", model=model, **options)
    if provider == "deepseek":
        return legacy(context.credential_store.get() or "", model=model, **options)
    raise TranslationProviderError("request", "请在 AI 服务中选择文字服务商。")


def speech_request(settings, text, speed):
    if settings.tts_provider == "openai":
        return TTSRequest(text=text, provider="openai", model=settings.openai_tts_model, speed=speed,
                          voice_id=settings.openai_voice, audio_format="wav", sample_rate=24000)
    return TTSRequest(text=text, provider=settings.tts_provider, model=settings.tts_model,
                      voice_id=settings.tts_voice_id, speed=speed)


def speech_provider(context, request, legacy=MiniMaxTTSProvider, *, timeout=15):
    if request.provider == "openai":
        return OpenAISpeechProvider(context.openai_credential_store.get() or "")
    if request.provider == "minimax":
        return legacy(context.tts_credential_store.get() or "", timeout=timeout)
    raise TTSProviderError("request", "请在 AI 服务中选择朗读服务商。")


def probe_openai(context, settings):
    key = context.openai_credential_store.get() or ""
    models = dict.fromkeys(model for provider, model in (settings.route(t) for t in TEXT_TASKS)
                           if provider == "openai")
    jobs = [("文字", model) for model in models or [settings.openai_model]]
    jobs += [("朗读", settings.openai_tts_model), ("评测", ASSESS_MODEL)]
    results = []
    for name, model in jobs:
        try:
            if name == "朗读":
                request = speech_request(replace(settings, tts_provider="openai"), "Hello.", 1.0)
                OpenAISpeechProvider(key).synthesize(request)
            else:
                OpenAITextProvider(key, model=model).test_connection(with_audio=name == "评测")
            status = "可用"
        except (TranslationProviderError, TTSProviderError) as exc:
            status = str(exc)
        except Exception:
            status = "测试未完成，请检查网络和模型设置。"
        results.append(f"{name} · {model}　{status}")
    return "\n".join(results)
