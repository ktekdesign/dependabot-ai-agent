"""Testes do ponto de entrada: cada comando chama a função certa."""

import sys

import pytest

import main


@pytest.fixture
def calls(monkeypatch):
    called = {}

    import dependabot_fixer.notify as notify
    import dependabot_fixer.runner as runner

    monkeypatch.setattr(runner, "run", lambda repos=None: called.setdefault("fix", repos) or 0)
    monkeypatch.setattr(runner, "list_repos", lambda: called.setdefault("repos", True) and 0)
    monkeypatch.setattr(notify, "test_email", lambda: called.setdefault("test-email", True) and 0)
    return called


def test_sem_comando_roda_fix_em_todos(calls):
    assert main.main([]) == 0
    assert "fix" in calls and not calls["fix"]


def test_fix_com_repos(calls):
    main.main(["fix", "eu/a", "eu/b"])
    assert calls["fix"] == ["eu/a", "eu/b"]


def test_outros_comandos(calls):
    main.main(["repos"])
    main.main(["test-email"])
    assert calls.keys() >= {"repos", "test-email"}


def test_help_nao_carrega_langgraph(capsys):
    with pytest.raises(SystemExit):
        main.main(["--help"])
    assert "test-email" in capsys.readouterr().out
    assert "dependabot_fixer.graph" not in sys.modules
