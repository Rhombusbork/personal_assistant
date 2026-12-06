from pa import autoplay


def test_play_then_resume_yes(monkeypatch):
    calls = []
    monkeypatch.setattr(autoplay.time, "sleep", lambda s: None)

    def press(title, names, dry=False, need=""):
        calls.append((names, need))
        return "invoked"
    monkeypatch.setattr(autoplay, "press", press)
    assert autoplay.play_when_ready("강의") == "invoked"
    assert calls == [(autoplay.NAMES, ""), (autoplay.RESUME_BTN, autoplay.RESUME_TEXT)]


def test_resume_yes_only_when_text_shown(monkeypatch):
    monkeypatch.setattr(autoplay.time, "sleep", lambda s: None)
    monkeypatch.setattr(autoplay, "press", lambda t, n, dry=False, need="": "none")
    assert autoplay.resume_if_asked("강의") is False


def test_script_needs_text(monkeypatch):
    seen = []
    monkeypatch.setattr(autoplay.osutil, "IS_WSL", True)
    monkeypatch.setattr(autoplay, "_ps", lambda s: seen.append(s) or ["none"])
    autoplay.press_resume("강의")
    assert "$need = '이어서 보시겠습니까'" in seen[0] and "'예'" in seen[0]
