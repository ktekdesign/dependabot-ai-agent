"""Email de resumo único para uma execução sobre vários repositórios (sem dependências externas)."""

from dependabot_fixer.usage import estimate_cost

TESTS = {None: "testes não rodados", True: "testes passaram", False: "testes FALHARAM (draft)"}
ACTIONABLE = {"pr_created", "pr_already_open", "no_changes", "error"}


def build_digest(results: list[dict], notify_when_clean: bool = False) -> tuple[str, str] | None:
    """Devolve (assunto, corpo), ou None quando não há nada que precise da sua atenção."""
    by: dict[str, list[dict]] = {}
    for r in results:
        by.setdefault(r.get("status") or "error", []).append(r)

    if not (ACTIONABLE & by.keys()) and not notify_when_clean:
        return None

    new, waiting = by.get("pr_created", []), by.get("pr_already_open", [])
    unfixed, errors = by.get("no_changes", []), by.get("error", [])
    disabled, clean = by.get("alerts_disabled", []), by.get("no_alerts", [])

    def model_tag(r: dict) -> str:
        tag = ""
        if r.get("escalated"):
            tag += f", corrigido por {r.get('model_name')} após escalada"
        if r.get("still_vulnerable"):
            tag += f", {len(r['still_vulnerable'])} alerta(s) AINDA VULNERÁVEL(IS) (draft)"
        return tag

    sections = []
    if new:
        sections.append(f"PRs NOVOS PARA APROVAR ({len(new)})\n" + "\n".join(
            f"- {r['repo']}: {r['pr_url']} ({TESTS[r.get('test_ok')]}{model_tag(r)})" for r in new))
    if waiting:
        sections.append(f"AINDA AGUARDANDO SUA APROVAÇÃO ({len(waiting)})\n" + "\n".join(
            f"- {r['repo']}: {r['pr_url']}" for r in waiting))
    if unfixed:
        sections.append(f"NÃO CONSEGUI CORRIGIR ({len(unfixed)})\n" + "\n\n".join(
            f"- {r['repo']}\n{(r.get('agent_summary') or '')[:600]}" for r in unfixed))
    if errors:
        sections.append(f"ERROS ({len(errors)})\n" + "\n".join(
            f"- {r['repo']}: {r.get('error', 'erro desconhecido')}" for r in errors))
    if disabled:
        sections.append(
            f"ALERTAS DO DEPENDABOT DESATIVADOS ({len(disabled)})\n"
            + "\n".join(f"- {r['repo']}" for r in disabled)
            + "\nAtive em Settings → Code security → Dependabot alerts."
        )
    sections.append(f"Sem alertas pendentes: {len(clean)} de {len(results)} repositório(s).")

    # Alertas que ficaram com o Dependabot (em repos que o agente pulou ou corrigiu em parte)
    by_pr = sum(len((r.get("skipped") or {}).get("dependabot_pr", [])) for r in results)
    recent = sum(len((r.get("skipped") or {}).get("too_recent", [])) for r in results)
    dev = sum(len((r.get("skipped") or {}).get("dev", [])) for r in results)
    if by_pr or recent or dev:
        sections.append(
            f"Deixados para o Dependabot: {by_pr} alerta(s) com PR dele já aberto, "
            f"{recent} alerta(s) recentes aguardando ele tentar primeiro, "
            f"{dev} alerta(s) de dependências de desenvolvimento (não vão para produção)."
        )
    total = sum(estimate_cost(r.get("usage")) or 0 for r in results)
    sections.append(f"Custo estimado do Claude nesta execução: US$ {total:.2f}")

    if new:
        subject = f"[Dependabot AI] {len(new)} PR(s) novo(s) para aprovar"
    elif waiting:
        subject = f"[Dependabot AI] {len(waiting)} PR(s) aguardando sua aprovação"
    elif errors or unfixed:
        subject = f"[Dependabot AI] {len(errors) + len(unfixed)} repositório(s) precisam de atenção"
    else:
        subject = "[Dependabot AI] Tudo limpo"
    return subject, "\n\n".join(sections)
