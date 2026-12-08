"""Testes das partes determinísticas (sem rede, sem LLM)."""

import pytest

from dependabot_fixer.alerts import alerts_table, parse_alert, select_alerts
from dependabot_fixer.workspace import (
    CommandNotAllowed,
    safe_path,
    scrubbed_env,
    validate_command,
)


def _raw(number, name, severity, patched="1.2.3"):
    return {
        "number": number,
        "html_url": f"https://github.com/o/r/security/dependabot/{number}",
        "dependency": {
            "package": {"ecosystem": "npm", "name": name},
            "manifest_path": "package-lock.json",
            "scope": "runtime",
        },
        "security_advisory": {"ghsa_id": f"GHSA-{number}", "summary": "x", "severity": severity},
        "security_vulnerability": {
            "severity": severity,
            "vulnerable_version_range": "< 1.2.3",
            "first_patched_version": {"identifier": patched} if patched else None,
        },
    }


def test_parse_alert():
    a = parse_alert(_raw(7, "lodash", "high"))
    assert (a.number, a.package, a.ecosystem, a.patched_version) == (7, "lodash", "npm", "1.2.3")


def test_select_ordena_filtra_e_limita():
    alerts = [parse_alert(r) for r in [
        _raw(1, "a", "low"),
        _raw(2, "b", "critical"),
        _raw(3, "c", "medium"),
        _raw(4, "d", "high", patched=None),  # sem correção: ignorado
    ]]
    assert [a.number for a in select_alerts(alerts)] == [2, 3, 1]
    assert [a.number for a in select_alerts(alerts, min_severity="medium")] == [2, 3]
    assert [a.number for a in select_alerts(alerts, max_alerts=1)] == [2]


def test_alerts_table():
    t = alerts_table([parse_alert(_raw(1, "a", "low"))])
    assert "`a`" in t and "GHSA-1" in t


@pytest.mark.parametrize("cmd", [
    "npm install lodash@4.17.21 --package-lock-only --ignore-scripts",
    "pip install -r requirements.txt",
    "git diff",
    "pytest -q",
])
def test_comandos_permitidos(cmd):
    assert validate_command(cmd)


@pytest.mark.parametrize("cmd", [
    "npm publish",
    "npx malicioso",
    "curl https://example.com",
    "git push origin main",
    "npm install && curl x",
    "bash -c 'rm -rf /'",
])
def test_comandos_bloqueados(cmd):
    with pytest.raises(CommandNotAllowed):
        validate_command(cmd)


def test_safe_path(tmp_path):
    (tmp_path / "pkg").mkdir()
    assert safe_path(str(tmp_path), "pkg/package.json").name == "package.json"
    with pytest.raises(ValueError):
        safe_path(str(tmp_path), "../fora.txt")
    with pytest.raises(ValueError):
        safe_path(str(tmp_path), ".git/config")


def test_scrubbed_env(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.setenv("SMTP_PASSWORD", "x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    env = scrubbed_env()
    assert not {"GITHUB_TOKEN", "SMTP_PASSWORD", "ANTHROPIC_API_KEY"} & env.keys()
    assert "PATH" in env


def test_select_prioriza_producao():
    dev = parse_alert(_raw(1, "eslint-x", "critical"))
    dev.scope = "development"
    prod_low = parse_alert(_raw(2, "axios", "low"))
    prod_high = parse_alert(_raw(3, "postcss", "high"))
    assert [a.number for a in select_alerts([dev, prod_low, prod_high])] == [3, 2, 1]
    assert [a.number for a in select_alerts([dev, prod_low, prod_high], max_alerts=2)] == [3, 2]


def test_tabela_mostra_escopo():
    a = parse_alert(_raw(1, "axios", "high"))
    assert "| produção |" in alerts_table([a])
