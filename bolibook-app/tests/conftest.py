import pytest


@pytest.fixture(autouse=True)
def ignore_local_settings(monkeypatch):
    """Tests must not depend on whatever is in the developer's .env (loaded when backend.main is imported)."""
    import backend.main  # noqa: F401  - load .env first, then clear what affects behaviour

    for name in ("FIREBASE_API_KEY", "APP_PASSCODE", "OWNER_EMAILS", "CLERK_EMAILS", "SESSION_SECRET",
                 "DATA_BACKEND", "REVIEW_MUNIM_CODE", "REVIEW_ARHTIYA_CODE", "REVIEW_FARMER_CODE", "REVIEW_FARMER_NAME", "RULES_DATA_STORE", "VOICE_ENGINE", "K_SERVICE", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
