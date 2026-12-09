"""Brief audio pre-generation retired 8 Dec 2026 (Principal P4): the scheduler makes no TTS request after any brief."""
import inspect

from intelligence import scheduler


def test_pregeneration_function_is_gone():
    assert not hasattr(scheduler, "_pregenerate_brief_audio")
    assert not hasattr(scheduler, "_layered_audio_on")


def test_no_brief_job_calls_tts():
    src = inspect.getsource(scheduler)
    for needle in ("/api/tts/generate", "TTS_SERVICE_URL", "KOKORO_SERVICE_URL", "_pregenerate_brief_audio("):
        assert needle not in src
