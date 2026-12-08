"""Ponto de entrada único do projeto.

    python3 main.py                        # roda o agente Dependabot em todos os repos da conta
    python3 main.py fix owner/repo [...]   # só nos repos informados
    python3 main.py repos                  # lista os repos que seriam monitorados
    python3 main.py test-email             # testa o envio de email
"""

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="main.py",
        description="Agente Dependabot AI: corrige vulnerabilidades e abre PRs para aprovação.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Sem comando, executa `fix` em todos os repositórios da conta.",
    )
    sub = parser.add_subparsers(dest="command")

    fix = sub.add_parser("fix", help="corrige alertas e abre PRs (padrão)")
    fix.add_argument("repos", nargs="*", metavar="owner/repo",
                     help="repos a processar; vazio = REPOS do .env ou todos da conta")
    sub.add_parser("repos", help="lista os repos que seriam monitorados")
    sub.add_parser("test-email", help="envia um email de teste")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    command = args.command or "fix"

    # Imports dentro de cada comando: `--help` e `test-email` não carregam LangGraph.
    if command == "fix":
        from dependabot_fixer.runner import run
        return run(getattr(args, "repos", None))
    if command == "repos":
        from dependabot_fixer.runner import list_repos
        return list_repos()
    if command == "test-email":
        from dependabot_fixer.notify import test_email
        return test_email()
    return 2


if __name__ == "__main__":
    sys.exit(main())
