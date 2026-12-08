"""Parsing e seleção dos alertas do Dependabot (sem dependências externas)."""

from dataclasses import dataclass

SEVERITY_ORDER = {"low": 0, "medium": 1, "moderate": 1, "high": 2, "critical": 3}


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
    )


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
