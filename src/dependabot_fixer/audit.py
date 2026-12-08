"""Confere, depois das mudanças do agente, se os alertas npm realmente foram corrigidos.

O LLM pode achar que corrigiu (ex.: um `overrides` que o npm não aplicou). Aqui a palavra
final é do `npm audit` rodado sobre o lockfile novo, comparando advisory por advisory (GHSA).
"""

import json
import os
import subprocess

from dependabot_fixer.alerts import Alert
from dependabot_fixer.workspace import safe_path, scrubbed_env


def still_vulnerable(audit_report: dict, alerts: list[Alert]) -> list[dict]:
    """Alertas cujo advisory (GHSA) ainda aparece no relatório do `npm audit --json`."""
    vulns = audit_report.get("vulnerabilities") or {}
    remaining = []
    for a in alerts:
        entry = vulns.get(a.package) or {}
        for via in entry.get("via") or []:
            # Strings em "via" são pacotes dependentes; dicts são advisories do próprio pacote.
            if isinstance(via, dict) and a.ghsa and a.ghsa.lower() in (via.get("url") or "").lower():
                remaining.append({"number": a.number, "package": a.package, "ghsa": a.ghsa})
                break
    return remaining


def _manifest_dir(alert: Alert) -> str:
    return os.path.dirname(alert.manifest) or "."


def check_npm_alerts(workdir: str, alerts: list[Alert], timeout: int = 300) -> list[dict] | None:
    """Roda `npm audit` em cada pasta com alertas npm. None = não foi possível conferir."""
    npm_alerts = [a for a in alerts if a.ecosystem == "npm"]
    if not npm_alerts:
        return []

    by_dir: dict[str, list[Alert]] = {}
    for a in npm_alerts:
        by_dir.setdefault(_manifest_dir(a), []).append(a)

    remaining: list[dict] = []
    for subdir, dir_alerts in by_dir.items():
        try:
            cwd = safe_path(workdir, subdir)
            p = subprocess.run(
                ["npm", "audit", "--package-lock-only", "--json"],
                cwd=cwd, capture_output=True, text=True, timeout=timeout, env=scrubbed_env(),
            )
            # npm audit sai com código != 0 quando há vulnerabilidades; o JSON vale mesmo assim.
            report = json.loads(p.stdout or "{}")
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return None
        if "vulnerabilities" not in report:
            return None
        remaining.extend(still_vulnerable(report, dir_alerts))
    return remaining


def format_remaining(remaining: list[dict] | None) -> str:
    if not remaining:
        return ""
    return "\n".join(f"- #{r['number']} `{r['package']}` ({r['ghsa']})" for r in remaining)
