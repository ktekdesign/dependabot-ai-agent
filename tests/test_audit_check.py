"""Verificação pós-correção com npm audit: o agente não pode declarar sucesso sem confirmar."""

import json
import os
import stat

from dependabot_fixer.alerts import Alert
from dependabot_fixer.audit import check_npm_alerts, format_remaining, still_vulnerable
from dependabot_fixer.digest import build_digest
from dependabot_fixer.policy import escalation_note, should_escalate

OPUS = "claude-opus-5-5"


def _alert(n, pkg, ghsa, manifest="package-lock.json", eco="npm"):
    return Alert(number=n, package=pkg, ecosystem=eco, manifest=manifest, scope="runtime",
                 severity="high", ghsa=ghsa, summary="", vulnerable_range="<1",
                 patched_version="1.0.0", url="")


# Relatório no formato do `npm audit --json`, como no caso do PR #13:
# axios continua vulnerável (dentro do @sendgrid/client); immutable foi corrigido.
REPORT = {
    "vulnerabilities": {
        "axios": {"via": [{"url": "https://github.com/advisories/GHSA-mmx7-hfxf-jppx"}]},
        "@sendgrid/client": {"via": ["axios"]},  # dependente, não o advisory em si
        "postcss": {"via": [{"url": "https://github.com/advisories/GHSA-qx2v-qp2m-jg93"}]},
    }
}


def test_still_vulnerable_compara_por_ghsa():
    alerts = [
        _alert(152, "axios", "GHSA-mmx7-hfxf-jppx"),        # continua
        _alert(85, "immutable", "GHSA-wf6x-7x77-mvgw"),     # sumiu: corrigido
        _alert(153, "axios", "GHSA-xxxx-corrigido-xxxx"),   # mesmo pacote, outro advisory já corrigido
        _alert(9, "@sendgrid/client", "GHSA-qualquer"),     # só aparece como dependente
    ]
    remaining = still_vulnerable(REPORT, alerts)
    assert [r["number"] for r in remaining] == [152]
    assert "#152 `axios` (GHSA-mmx7-hfxf-jppx)" in format_remaining(remaining)


def test_check_npm_alerts_roda_npm_audit_por_pasta(tmp_path, monkeypatch):
    # npm falso que devolve o relatório, como o npm real faz (com exit code 1).
    bindir = tmp_path / "bin"
    bindir.mkdir()
    npm = bindir / "npm"
    npm.write_text(f"#!/bin/sh\necho '{json.dumps(REPORT)}'\nexit 1\n")
    npm.chmod(npm.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    (tmp_path / "repo" / "web").mkdir(parents=True)

    alerts = [_alert(152, "axios", "GHSA-mmx7-hfxf-jppx", manifest="web/package-lock.json"),
              _alert(1, "requests", "GHSA-py", manifest="requirements.txt", eco="pip")]
    remaining = check_npm_alerts(str(tmp_path / "repo"), alerts)
    assert [r["number"] for r in remaining] == [152]


def test_check_npm_alerts_sem_npm_devolve_none(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))  # npm não existe
    assert check_npm_alerts(str(tmp_path), [_alert(1, "axios", "GHSA-x")]) is None


def test_check_npm_alerts_sem_alertas_npm():
    assert check_npm_alerts("/tmp", [_alert(1, "requests", "G", eco="pip")]) == []


def test_escala_quando_ainda_vulneravel():
    state = {"status": "changes_ready", "test_ok": True, "model_name": "claude-sonnet-5-5",
             "still_vulnerable": [{"number": 152, "package": "axios", "ghsa": "GHSA-a"}],
             "agent_summary": "corrigi tudo"}
    assert should_escalate(state, OPUS) is True
    note = escalation_note(state)
    assert "npm audit continuou acusando" in note and "#152 axios" in note


def test_nao_escala_quando_audit_limpo():
    state = {"status": "changes_ready", "test_ok": True, "model_name": "claude-sonnet-5-5",
             "still_vulnerable": []}
    assert should_escalate(state, OPUS) is False


def test_digest_avisa_ainda_vulneravel():
    _, body = build_digest([{"repo": "eu/a", "status": "pr_created", "pr_url": "u",
                             "test_ok": True, "still_vulnerable": [{"number": 1}]}])
    assert "1 alerta(s) AINDA VULNERÁVEL(IS) (draft)" in body
