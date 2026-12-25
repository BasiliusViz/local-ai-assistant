"""Общая подготовка тестов pytest: настоящие настройки пользователя не трогаем."""

import pytest


@pytest.fixture(autouse=True)
def required_file(monkeypatch, tmp_path):
    """Тесты не читают и не пишут настоящий ~/.local-ai/jira_required.json."""
    monkeypatch.setenv("JIRA_REQUIRED_FILE", str(tmp_path / "jira_required.json"))
