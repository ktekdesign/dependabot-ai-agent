"""Testes da seleção de repositórios e do email de resumo."""

from dependabot_fixer.digest import build_digest
from dependabot_fixer.repos import filter_repos


def _repo(name, **kw):
    return {"full_name": name, "archived": False, "disabled": False, "fork": False,
            "permissions": {"push": True}, **kw}


def test_filter_repos():
    raw = [
        _repo("eu/app-b"),
        _repo("eu/app-a"),
        _repo("eu/arquivado", archived=True),
        _repo("eu/fork", fork=True),
        _repo("eu/so-leitura", permissions={"push": False}),
        _repo("eu/old-site"),
    ]
    assert filter_repos(raw, exclude=["eu/old-*"]) == ["eu/app-a", "eu/app-b"]
    assert "eu/fork" in filter_repos(raw, include_forks=True)


def test_digest_sem_nada_pendente_nao_envia():
    results = [{"repo": "eu/a", "status": "no_alerts"}, {"repo": "eu/b", "status": "alerts_disabled"}]
    assert build_digest(results) is None
    assert build_digest(results, notify_when_clean=True)[0] == "[Dependabot AI] Tudo limpo"


def test_digest_com_pr_novo():
    results = [
        {"repo": "eu/a", "status": "pr_created", "pr_url": "https://x/1", "test_ok": True},
        {"repo": "eu/b", "status": "pr_already_open", "pr_url": "https://x/2"},
        {"repo": "eu/c", "status": "error", "error": "boom"},
        {"repo": "eu/d", "status": "no_alerts"},
    ]
    subject, body = build_digest(results)
    assert subject == "[Dependabot AI] 1 PR(s) novo(s) para aprovar"
    assert "https://x/1 (testes passaram)" in body
    assert "AINDA AGUARDANDO" in body and "boom" in body
    assert "1 de 4" in body
