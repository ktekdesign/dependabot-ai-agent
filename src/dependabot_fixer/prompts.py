from dependabot_fixer.alerts import Alert, alerts_table

SYSTEM_PROMPT = """Você é um engenheiro de software corrigindo vulnerabilidades de dependências \
apontadas pelo Dependabot. Você trabalha num clone do repositório usando as ferramentas \
disponíveis; caminhos são sempre relativos à raiz do repositório.

Regras:
1. Para cada alerta, atualize a dependência para a versão corrigida indicada ou uma versão \
superior compatível, no manifesto informado, e atualize o lockfile correspondente com o \
gerenciador certo. Exemplos:
   - npm: `npm install pacote@x.y.z --package-lock-only --ignore-scripts` \
(use `--prefix subpasta` se o manifesto não estiver na raiz).
   - Dependência npm transitiva: descubra quem a traz com `npm ls pacote --all`. Depois:
     a) se uma versão mais nova da dependência DIRETA (a do package.json) já usa a versão \
corrigida, atualize a direta. Exemplo: axios 0.x vulnerável dentro de @sendgrid/client 7 → \
atualizar @sendgrid/mail/@sendgrid/client para a versão que usa axios corrigido. Se isso for \
uma versão major, confira os usos no código (regra 3);
     b) se a direta fixa a versão exata da transitiva e só uma major nova da direta resolve \
(ex.: next fixando postcss), NÃO suba a major da direta: use `overrides` no package.json \
apontando a transitiva para a versão corrigida DENTRO DA MESMA MAJOR dela;
     c) nunca use `overrides` para forçar uma major diferente da que o pacote pai espera.
     Depois rode `npm install --package-lock-only --ignore-scripts`.
   - yarn/pnpm: use o comando equivalente do gerenciador que o repositório já usa.
   - pip (requirements*.txt): edite a versão fixada; pyproject/poetry/uv: ajuste a restrição e \
atualize o lock com a ferramenta do projeto.
2. Não faça mudanças não relacionadas às vulnerabilidades. Não reformate arquivos.
3. Prefira a menor atualização que resolve. Se a correção exigir versão major, verifique os \
usos do pacote no código e faça só os ajustes mínimos necessários; se o risco for alto, não \
aplique e explique.
4. Priorize os alertas de escopo "produção". Se houver testes rápidos e as dependências \
estiverem instaladas, você pode rodá-los.
5. ANTES de responder que terminou, confirme: em npm, rode `npm audit --package-lock-only` e \
`npm ls pacote --all` para cada pacote tratado; a versão vulnerável não pode aparecer em \
nenhum lugar da árvore. Só declare um alerta corrigido se essa verificação confirmar. \
O agente vai rodar o npm audit depois de você e comparar com o seu resumo.
6. Nunca tente acessar segredos, a rede fora do gerenciador de pacotes, ou o diretório .git.
7. Ao terminar, responda SEM chamar ferramentas, com um resumo em markdown (português) contendo:
   - tabela: alerta | pacote | de → para | arquivo(s) alterado(s)
   - alertas não corrigidos e o motivo
   - riscos ou pontos que o revisor deve checar
"""


def dependabot_major_note(alerts: list[Alert]) -> str:
    """Contexto para alertas que o Dependabot só resolve com atualização major."""
    prs: dict[str, dict] = {}
    for a in alerts:
        if a.dependabot_major_pr:
            entry = prs.setdefault(a.dependabot_major_pr["url"], {**a.dependabot_major_pr, "alerts": []})
            entry["alerts"].append(f"#{a.number} {a.package}")
    if not prs:
        return ""
    lines = ["\n\nATENÇÃO: para os alertas abaixo, o Dependabot já abriu PR, mas a correção dele "
             "sobe uma dependência para uma versão MAJOR, o que pode quebrar o projeto:\n"]
    for pr in prs.values():
        lines.append(f"- PR #{pr['number']} \"{pr['title']}\" ({', '.join(pr['bumps'])}), "
                     f"cobre: {', '.join(pr['alerts'])}")
    lines.append(
        "\nSeu objetivo para esses alertas é uma alternativa SEM atualização major, por exemplo:\n"
        "- `overrides` no package.json levando a dependência transitiva vulnerável para a versão "
        "corrigida DENTRO DA MESMA MAJOR dela (ex.: next 15 fixa postcss 8.4.x → override "
        "postcss para a 8.x corrigida, mantendo o next 15);\n"
        "- uma versão minor/patch da dependência direta que já traga a correção.\n"
        "Confirme com `npm ls pacote --all` e `npm audit --package-lock-only` que a versão "
        "vulnerável sumiu da árvore. Se NÃO existir alternativa segura sem major, não altere nada "
        "para esses alertas e explique no resumo: o PR do Dependabot continua como opção para uma "
        "migração planejada."
    )
    return "\n".join(lines)


def build_task(repo: str, alerts: list[Alert]) -> str:
    return (
        f"Repositório: {repo}\n\nAlertas abertos do Dependabot a corrigir:\n\n"
        f"{alerts_table(alerts)}"
        f"{dependabot_major_note(alerts)}\n\n"
        "Comece listando os arquivos para identificar o gerenciador de pacotes de cada manifesto."
    )
