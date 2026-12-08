"""Parsing e seleção dos alertas do Dependabot (sem dependências externas)."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

SEVERITY_ORDER = {"low": 0, "medium": 1, "moderate": 1, "high": 2, "critical": 3}
DEPENDABOT_LOGIN = "dependabot[bot]"


@dataclass
class Alert:
    number: int
    package: str
    ecosystem: str
    manifest: str
    scope: str | None
    severity: str
    ghsa: str
    summary: str
    vulnerable_range: str
    patched_version: str | None
    url: str
    created_at: str = ""  # ISO 8601, ex.: 2026-12-07T09:00:00Z


def parse_alert(raw: dict) -> Alert:
    dep = raw.get("dependency") or {}
    pkg = dep.get("package") or {}
    adv = raw.get("security_advisory") or {}
    vuln = raw.get("security_vulnerability") or {}
    patched = (vuln.get("first_patched_version") or {}).get("identifier")
    return Alert(
        number=raw["number"],
        package=pkg.get("name", ""),
        ecosystem=pkg.get("ecosystem", ""),
        manifest=dep.get("manifest_path", ""),
        scope=dep.get("scope"),
        severity=(vuln.get("severity") or adv.get("severity") or "low").lower(),
        ghsa=adv.get("ghsa_id", ""),
        summary=adv.get("summary", ""),
        vulnerable_range=vuln.get("vulnerable_version_range", ""),
        patched_version=patched,
        url=raw.get("html_url", ""),
        created_at=raw.get("created_at") or "",
    )


# ---------------------------------------------------------------- convivência com o Dependabot

def dependabot_pulls(open_pulls: list[dict]) -> list[dict]:
    """PRs abertos pelo próprio Dependabot (individuais ou agrupados)."""
    return [
        pr for pr in open_pulls
        if (pr.get("user") or {}).get("login") == DEPENDABOT_LOGIN
        or (pr.get("head") or {}).get("ref", "").startswith("dependabot/")
    ]


def _mentions_package(text: str, package: str) -> bool:
    # Nome exato: não casa "lodash" dentro de "lodash.merge", "lodash-es" ou "@x/lodash",
    # mas aceita "lodash" seguido de espaço, crase, pontuação ou versão ("lodash-4.17.21").
    pattern = rf"(?<![\w@/.\-]){re.escape(package)}(?![\w/]|[.\-][A-Za-z_])"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


def covering_pull(alert: Alert, pulls: list[dict]) -> dict | None:
    """PR do Dependabot que já atualiza o pacote do alerta.

    Usa título ("Bump lodash from 4.17.20 to 4.17.21") e corpo (PRs agrupados listam
    "Updates `lodash` from ... to ...").
    """
    if not alert.package:
        return None
    for pr in pulls:
        text = f"{pr.get('title') or ''}\n{pr.get('body') or ''}"
        if _mentions_package(text, alert.package):
            return pr
    return None


def skipped_summary(skipped: dict | None) -> str:
    """Texto curto sobre o que ficou com o Dependabot; vazio se nada foi pulado."""
    skipped = skipped or {}
    lines = []
    for s in skipped.get("dependabot_pr", []):
        lines.append(f"- #{s['number']} `{s['package']}`: PR do Dependabot já aberto ({s['pr_url']})")
    for s in skipped.get("too_recent", []):
        lines.append(f"- #{s['number']} `{s['package']}`: alerta com {s['age_hours']}h, "
                     "aguardando o Dependabot tentar primeiro")
    return "\n".join(lines)


def _age_hours(created_at: str, now: datetime) -> float | None:
    if not created_at:
        return None
    try:
        created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (now - created) / timedelta(hours=1)


def leave_to_dependabot(alerts: list[Alert], pulls: list[dict], min_age_hours: float = 24,
                        skip_dependabot_prs: bool = True,
                        now: datetime | None = None) -> tuple[list[Alert], dict[str, list[dict]]]:
    """Separa os alertas que o Dependabot já está tratando (ou ainda pode tratar).

    Devolve (alertas para o agente, {"dependabot_pr": [...], "too_recent": [...]}).
    """
    now = now or datetime.now(timezone.utc)
    pulls = dependabot_pulls(pulls) if skip_dependabot_prs else []
    mine: list[Alert] = []
    skipped: dict[str, list[dict]] = {"dependabot_pr": [], "too_recent": []}
    for a in alerts:
        pr = covering_pull(a, pulls)
        if pr:
            skipped["dependabot_pr"].append(
                {"number": a.number, "package": a.package, "pr_url": pr.get("html_url", "")})
            continue
        age = _age_hours(a.created_at, now)
        if min_age_hours > 0 and age is not None and age < min_age_hours:
            skipped["too_recent"].append(
                {"number": a.number, "package": a.package, "age_hours": round(age, 1)})
            continue
        mine.append(a)
    return mine, skipped


def select_alerts(alerts: list[Alert], min_severity: str = "low", max_alerts: int = 10) -> list[Alert]:
    """Filtra por severidade mínima, ignora alertas sem versão corrigida e ordena do mais grave."""
    floor = SEVERITY_ORDER.get(min_severity.lower(), 0)
    eligible = [
        a for a in alerts
        if a.patched_version and SEVERITY_ORDER.get(a.severity, 0) >= floor
    ]
    eligible.sort(key=lambda a: (-SEVERITY_ORDER.get(a.severity, 0), a.number))
    return eligible[:max_alerts]


def alerts_table(alerts: list[Alert]) -> str:
    rows = [
        "| # | Pacote | Ecossistema | Manifesto | Severidade | Vulnerável | Corrigido em | Advisory |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for a in alerts:
        rows.append(
            f"| {a.number} | `{a.package}` | {a.ecosystem} | `{a.manifest}` | {a.severity} "
            f"| `{a.vulnerable_range}` | `{a.patched_version}` | [{a.ghsa}]({a.url}) |"
        )
    return "\n".join(rows)
