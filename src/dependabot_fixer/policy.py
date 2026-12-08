"""Regra de escalada de modelo (sem dependências externas)."""


def should_escalate(state: dict, escalation_model: str | None) -> bool:
    """Tenta de novo com o modelo mais forte se o primeiro não corrigiu, quebrou os testes
    ou deixou alertas que o npm audit ainda acusa.

    Só escala uma vez, e só se o modelo de escalada for diferente do usado.
    """
    if not escalation_model or state.get("escalated"):
        return False
    if state.get("model_name") == escalation_model:
        return False
    status = state.get("status")
    if status == "no_changes":
        return True
    return status == "changes_ready" and (
        state.get("test_ok") is False or bool(state.get("still_vulnerable"))
    )


def escalation_note(state: dict) -> str:
    """Contexto da tentativa anterior para o modelo de escalada."""
    failed_tests = state.get("test_ok") is False
    remaining = state.get("still_vulnerable") or []
    if state.get("status") == "no_changes":
        reasons = ["nenhuma mudança foi aplicada"]
    else:
        reasons = []
        if failed_tests:
            reasons.append("os testes falharam depois das mudanças")
        if remaining:
            reasons.append("o npm audit continuou acusando alertas que ela disse ter corrigido")
    note = (
        f"\n\nATENÇÃO: uma tentativa anterior com {state.get('model_name')} não resolveu "
        f"({'; '.join(reasons)}). O repositório foi restaurado ao estado original. Resumo dela:\n\n"
        f"{(state.get('agent_summary') or '(sem resumo)')[:3000]}"
    )
    if remaining:
        note += "\n\nAinda vulneráveis segundo o npm audit:\n" + "\n".join(
            f"- #{r['number']} {r['package']} ({r['ghsa']})" for r in remaining)
        note += ("\nConfirme a correção com `npm ls pacote --all` e "
                 "`npm audit --package-lock-only` antes de terminar.")
    if failed_tests:
        note += f"\n\nSaída dos testes:\n```\n{(state.get('test_output') or '')[-3000:]}\n```"
    return note
