"""Testes da convivência com o Dependabot: não duplicar PRs e dar tempo a ele."""

from datetime import datetime, timezone

import pytest

from dependabot_fixer.alerts import (
    Alert,
    covering_pull,
    dependabot_pulls,
    leave_to_dependabot,
    parse_alert,
    skipped_summary,
)
from dependabot_fixer.digest import build_digest

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def _alert(n, pkg, created="2026-12-01T00:00:00Z"):
    return Alert(number=n, package=pkg, ecosystem="npm", manifest="package-lock.json",
                 scope="runtime", severity="high", ghsa=f"GHSA-{n}", summary="",
                 vulnerable_range="<2", patched_version="2.0.0", url="", created_at=created)


def _pr(title, body="", login="dependabot[bot]", ref="dependabot/npm_and_yarn/x", url="https://pr"):
    return {"title": title, "body": body, "user": {"login": login}, "head": {"ref": ref},
            "html_url": url}


def test_parse_alert_le_created_at():
    raw = {"number": 1, "created_at": "2026-12-07T09:00:00Z", "dependency": {}, }
    assert parse_alert(raw).created_at == "2026-12-07T09:00:00Z"


def test_dependabot_pulls_ignora_humanos_e_o_proprio_agente():
    pulls = [
        _pr("Bump lodash from 1 to 2"),
        _pr("feat: tela nova", login="christian", ref="feature/x"),
        _pr("fix(deps): corrige", login="christian", ref="ai/dependabot-fix-1"),
    ]
    assert len(dependabot_pulls(pulls)) == 1


@pytest.mark.parametrize("title, body, pkg, esperado", [
    ("Bump lodash from 4.17.20 to 4.17.21", "", "lodash", True),
    ("Bump @babel/traverse from 7.1.0 to 7.23.2", "", "@babel/traverse", True),
    ("Bump the npm_and_yarn group across 1 directory with 3 updates",
     "Updates `lodash` from 4.17.20 to 4.17.21\nUpdates `axios` from 1.0 to 1.6", "axios", True),
    ("Bump lodash.merge from 4.6.1 to 4.6.2", "", "lodash", False),
    ("Bump lodash-es from 4.17.20 to 4.17.21", "", "lodash", False),
    ("Bump @types/lodash from 4.14 to 4.17", "", "lodash", False),
    ("Bump express from 4.17 to 4.21", "", "lodash", False),
])
def test_covering_pull_casa_nome_exato(title, body, pkg, esperado):
    assert (covering_pull(_alert(1, pkg), [_pr(title, body)]) is not None) is esperado


def test_leave_to_dependabot_separa_os_tres_casos():
    alerts = [
        _alert(1, "lodash"),                                   # tem PR do Dependabot
        _alert(2, "axios", created="2026-12-08T06:00:00Z"),    # 6h: recente demais
        _alert(3, "minimist"),                                 # antigo e sem PR: é do agente
    ]
    pulls = [_pr("Bump lodash from 4.17.20 to 4.17.21", url="https://github.com/x/pull/9")]
    mine, skipped = leave_to_dependabot(alerts, pulls, min_age_hours=24, now=NOW)
    assert [a.number for a in mine] == [3]
    assert skipped["dependabot_pr"][0]["pr_url"] == "https://github.com/x/pull/9"
    assert skipped["too_recent"][0]["age_hours"] == 6.0
    assert "aguardando o Dependabot" in skipped_summary(skipped)


def test_filtros_podem_ser_desligados():
    alerts = [_alert(1, "lodash", created="2026-12-08T11:00:00Z")]
    pulls = [_pr("Bump lodash from 1 to 2")]
    mine, _ = leave_to_dependabot(alerts, pulls, min_age_hours=0, skip_dependabot_prs=False, now=NOW)
    assert len(mine) == 1


def test_data_ausente_nao_bloqueia():
    mine, _ = leave_to_dependabot([_alert(1, "lodash", created="")], [], 24, now=NOW)
    assert len(mine) == 1


def test_digest_mostra_deixados_para_o_dependabot():
    results = [
        {"repo": "eu/a", "status": "pr_created", "pr_url": "u", "test_ok": True,
         "skipped": {"dependabot_pr": [{"number": 1, "package": "x", "pr_url": "p"}],
                     "too_recent": []}},
        {"repo": "eu/b", "status": "left_to_dependabot",
         "skipped": {"dependabot_pr": [], "too_recent": [{"number": 2, "package": "y",
                                                          "age_hours": 3}]}},
    ]
    _, body = build_digest(results)
    assert "1 alerta(s) com PR dele já aberto, 1 alerta(s) recentes" in body


def test_digest_so_com_dependabot_nao_envia():
    results = [{"repo": "eu/b", "status": "left_to_dependabot", "skipped": {}}]
    assert build_digest(results) is None


def test_split_dev_alerts():
    from dependabot_fixer.alerts import split_dev_alerts
    prod = _alert(1, "postcss")
    dev = _alert(2, "glob")
    dev.scope = "development"
    unknown = _alert(3, "x")
    unknown.scope = None
    keep, ignored = split_dev_alerts([prod, dev, unknown], include_dev=False)
    assert [a.number for a in keep] == [1, 3]          # escopo desconhecido conta como produção
    assert ignored == [{"number": 2, "package": "glob"}]
    keep, ignored = split_dev_alerts([prod, dev], include_dev=True)
    assert len(keep) == 2 and ignored == []
    assert "INCLUDE_DEV_ALERTS=false" in skipped_summary({"dev": [{"number": 2, "package": "glob"}]})


def test_digest_conta_alertas_de_dev():
    results = [{"repo": "eu/a", "status": "pr_created", "pr_url": "u", "test_ok": True,
                "skipped": {"dev": [{"number": 2, "package": "glob"}],
                            "dependabot_pr": [], "too_recent": []}}]
    _, body = build_digest(results)
    assert "1 alerta(s) de dependências de desenvolvimento" in body


def test_include_dev_alerts_padrao_false(monkeypatch):
    from dependabot_fixer.config import load_settings
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.delenv("INCLUDE_DEV_ALERTS", raising=False)
    assert load_settings().include_dev_alerts is False
    monkeypatch.setenv("INCLUDE_DEV_ALERTS", "true")
    assert load_settings().include_dev_alerts is True
