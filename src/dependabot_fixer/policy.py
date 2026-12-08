"""Regra de escalada de modelo (sem dependências externas)."""


def should_escalate(state: dict, escalation_model: str | None) -> bool:
    """Tenta de novo com o modelo mais forte se o primeiro não corrigiu ou quebrou os testes.

    Só escala uma vez, e só se o modelo de escalada for diferente do usado.
    """
    if not escalation_model or state.get("escalated"):
        return False
    if state.get("model_name") == escalation_model:
        return False
    status = state.get("status")
    return status == "no_changes" or (status == "changes_ready" and state.get("test_ok") is False)


def escalation_note(state: dict) -> str:
    """Contexto da tentativa anterior para o modelo de escalada."""
    failed_tests = state.get("test_ok") is False
    reason = "os testes falharam depois das mudanças" if failed_tests else "nenhuma mudança foi aplicada"
    note = (
        f"\n\nATENÇÃO: uma tentativa anterior com {state.get('model_name')} não resolveu "
        f"({reason}). O repositório foi restaurado ao estado original. Resumo dela:\n\n"
        f"{(state.get('agent_summary') or '(sem resumo)')[:3000]}"
    )
    if failed_tests:
        note += f"\n\nSaída dos testes:\n```\n{(state.get('test_output') or '')[-3000:]}\n```"
    return note
