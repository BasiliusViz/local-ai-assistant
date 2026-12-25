"""Тестам на рабочей машине: папка jira/ в образе лежит рядом с kb/, а здесь — в server/export/."""

import sys
from pathlib import Path

sys.path.insert(1, str(Path(__file__).resolve().parents[1] / "export"))
