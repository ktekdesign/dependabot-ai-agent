# dependabot-ai-agent

Agente de IA (LangGraph + Claude) que monitora os repositórios da sua conta GitHub, corrige as vulnerabilidades apontadas pelo Dependabot, abre um PR para você aprovar e te avisa por email.

## Por que, se o Dependabot já abre PRs?

O agente **complementa** o Dependabot em vez de concorrer com ele:

- **Dependabot security updates** (gratuito) cuida das atualizações simples.
- **O agente** cuida do que o Dependabot não resolve: conflitos no grafo de dependências ("cannot update to a non-vulnerable version"), dependências transitivas que precisam de `overrides` e atualizações major que exigem ajustes no código. Ele roda os testes, escala para um modelo mais forte se falhar e explica no PR o que revisar.

**Exceção importante:** se o PR do Dependabot só resolve um alerta **de produção** com uma atualização **major** (ex.: `Bump postcss and next`, ou um PR agrupado que leva o Next 15 → 16), o agente **não** pula o alerta. Alertas de dependências de desenvolvimento continuam com o Dependabot mesmo nesse caso, para não gastar com o que não vai para produção. Ele procura uma alternativa que não quebre o projeto, como um `overrides` da dependência transitiva dentro da mesma major, e confirma com `npm audit`. Se não houver alternativa segura, ele não altera nada e explica; o PR do Dependabot fica como opção para uma migração planejada.

Por padrão, o agente **só trata dependências de produção**: alertas de ferramentas de desenvolvimento (ESLint, Jest, Babel...) não chegam ao site/app e ficam com o Dependabot, sem custo de IA (`INCLUDE_DEV_ALERTS=true` muda isso).

Também por padrão, o agente **pula alertas que já têm PR do Dependabot aberto** (sem major) e **espera 24h** desde a criação do alerta, para o Dependabot tentar primeiro (`SKIP_DEPENDABOT_PRS`, `MIN_ALERT_AGE_HOURS`). Para esse fluxo funcionar, ative também *Dependabot security updates* (e, se quiser, *Grouped security updates*) em Settings → Code security.

## Setup

Requer Python 3.11 ou mais novo.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e . "langgraph-cli[inmem]" pytest
cp .env.example .env        # preencha as chaves
pytest                      # testes (sem chamar API)
```

## Comandos

Tudo passa pelo `main.py`:

```bash
python3 main.py                          # roda o agente em todos os repos da conta
python3 main.py fix seu-usuario/seu-repo # só nos repos informados
python3 main.py repos                    # lista os repos que seriam monitorados
python3 main.py test-email               # testa o envio de email
python3 main.py --help
```

Também dá para rodar e inspecionar um repo pelo LangGraph Studio: `langgraph dev` → grafo `dependabot_fixer` → input `{"repo": "seu-usuario/seu-repo"}`.

## Estrutura

```
main.py                         # ponto de entrada (CLI)
src/dependabot_fixer/
├── graph.py                    # grafo LangGraph: fetch → prepare → fixer ⇄ tools → verify (→ escalate) → open_pr → notify
├── runner.py                   # execução em vários repos + email de resumo
├── prompts.py                  # instruções do Claude
├── tools.py / workspace.py     # ferramentas do agente e sandbox de comandos/arquivos
├── github_client.py / gitops.py
├── alerts.py / repos.py / digest.py
├── usage.py / policy.py        # custo por modelo e regra de escalada
├── notify.py / config.py / state.py
scripts/setup_github_actions.sh # configura secrets/variables do Actions a partir do .env
.github/workflows/dependabot-fixer.yml
```

## Detalhes

### Como funciona

O `main.py` lista todos os repositórios da conta do token (ignora arquivados, forks e os de `EXCLUDE_REPOS`). Para cada um, roda o grafo abaixo e, no fim, manda **um único email de resumo**: PRs novos para aprovar, PRs ainda aguardando você, o que não deu para corrigir, erros e repos com alertas desativados. Se não houver nada pendente, não manda email.

Por repositório:

1. `fetch_alerts`: lê os alertas abertos via API. Se já existe PR do agente aberto, só te lembra por email. Deixa com o Dependabot os alertas que já têm PR dele ou que têm menos de 24h.
2. `prepare_repo`: clona o repo e cria o branch `ai/dependabot-fix-<data>`.
3. `fixer` ⇄ `tools`: o Claude lê manifestos, atualiza versões e regenera lockfiles (máx. 40 passos).
4. `verify`: confere se houve mudança, roda o `TEST_COMMAND` (se configurado) e, para alertas npm, roda `npm audit --package-lock-only` para confirmar, advisory por advisory (GHSA), que os alertas sumiram. O resumo do LLM não basta: se algum continuar vulnerável, o agente escala ou abre o PR como draft.
5. `escalate` (só se preciso): se o Sonnet não mudou nada, quebrou os testes ou deixou alertas que o `npm audit` ainda acusa, o clone é restaurado e o Opus tenta de novo, recebendo o resumo e os problemas da primeira tentativa.
6. `open_pr`: commit, push e PR com tabela de alertas, resumo, modelo usado, custo estimado e resultado dos testes. Se os testes falharem, o PR abre como **draft**.
7. `notify`: email individual só quando o grafo roda sozinho (ex.: pelo Studio). Pelo `main.py`, tudo vai no email de resumo.

Nada é mergeado automaticamente: o merge é sempre você quem faz.

### Modelos e custo

- **1ª tentativa:** `MODEL_NAME` (padrão `claude-sonnet-5-5`), o melhor custo-benefício para a maioria das correções.
- **2ª tentativa:** `ESCALATION_MODEL` (padrão `claude-opus-5-5`), só quando a primeira não corrige ou quebra os testes. Use `ESCALATION_MODEL=none` para desativar.
- **Prompt caching:** cada chamada marca o cache, e a seguinte lê o prompt do sistema, as ferramentas e o histórico do loop a 1/20 do preço normal de entrada.
- O log, cada PR e o email de resumo mostram o custo estimado e quanto da entrada veio do cache. A tabela de preços fica em `src/dependabot_fixer/usage.py`.

### 1. Token do GitHub

GitHub → Settings → Developer settings → Fine-grained tokens → Generate new token.
Em *Repository access* escolha **All repositories**, para que repositórios criados depois também sejam monitorados, e dê as permissões:

| Permissão | Acesso |
|---|---|
| Contents | Read and write |
| Pull requests | Read and write |
| Dependabot alerts | Read-only |
| Metadata | Read-only |

Os alertas do Dependabot precisam estar ativados em cada repo (Settings → Code security). Os repositórios que estiverem com eles desativados aparecem listados no email de resumo. Para ativar em todos de uma vez: Settings da conta → Code security → *Dependabot alerts* → Enable all.

Um token fine-grained só enxerga **um dono**: sua conta pessoal **ou** uma organização. Para monitorar repos de uma organização também, rode o agente com um segundo token criado para ela (ou use um token classic com escopos `repo` e `security_events`, que tem acesso mais amplo).

### 2. Email

Com Gmail: ative a verificação em 2 etapas e crie uma **senha de app** (Conta Google → Segurança → Senhas de app). Use-a em `SMTP_PASSWORD`.
Com AWS SES: use o endpoint SMTP da região (ex.: `email-smtp.us-east-1.amazonaws.com`, porta 587) e as credenciais SMTP do SES.

### 3. Rodar

```bash
python3 main.py test-email                     # 1º: confirma o email
python3 main.py repos                          # 2º: confere quais repos entram
python3 main.py                                # todos os repos da conta
python3 main.py fix seu-usuario/seu-repo       # só um
```

A máquina precisa ter as ferramentas do projeto alvo (`node`/`npm`, `pip` etc.) para regenerar lockfiles.

### 4. Agendar (GitHub Actions)

Suba este projeto num repositório próprio. O workflow `.github/workflows/dependabot-fixer.yml` roda uma vez por semana, toda segunda-feira às 06:17 (horário da Bahia; o cron do GitHub usa UTC: `17 9 * * 1`) e também manualmente (Actions → Run workflow).

Jeito rápido: `./scripts/setup_github_actions.sh ktekdesign/dependabot-ai-agent` lê o `.env` e cria tudo abaixo via `gh` CLI.

Ou configure manualmente em Settings → Secrets and variables → Actions:

- **Secrets:** `FIXER_GITHUB_TOKEN`, `ANTHROPIC_API_KEY`, `SMTP_USER`, `SMTP_PASSWORD`
- **Variables:** `EMAIL_TO`, `SMTP_HOST`, `SMTP_PORT` e, opcionalmente, `REPOS` (vazio = todos), `EXCLUDE_REPOS`, `INCLUDE_FORKS`, `REPO_AFFILIATION`, `MIN_SEVERITY`, `TEST_COMMAND`, `MODEL_NAME`, `ESCALATION_MODEL`

O Claude só é chamado para repositórios que têm alertas abertos, então repos limpos não geram custo de API.

O runner do Actions é descartável, e isso também isola os comandos que o agente executa.

### Segurança

- O agente só roda comandos de uma lista permitida (npm, pip, poetry, cargo...), sem shell, sem `npx`/`publish`, e git só leitura.
- Lê e escreve só dentro do clone; o diretório `.git` fica bloqueado.
- Tokens, senhas e API keys são removidos do ambiente dos comandos. O token do GitHub vai só no header do `git clone/push` e nunca fica gravado no `.git/config`.
- O prompt orienta `--ignore-scripts`, mas `npm test`/`TEST_COMMAND` executam código do projeto e das dependências. Por isso, rode em ambiente isolado (Actions ou container).
- Registries privados que dependem de `NPM_TOKEN` etc. não vão funcionar, porque essas variáveis são removidas. Ajuste `SECRET_MARKERS` em `workspace.py` se precisar.
