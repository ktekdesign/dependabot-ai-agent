#!/usr/bin/env bash
# Configura secrets e variables do GitHub Actions a partir do .env local.
# Os valores vão direto do seu .env para o GitHub via `gh`; nada é impresso na tela.
#
# Uso: ./scripts/setup_github_actions.sh [owner/repo]
set -euo pipefail

REPO="${1:-ktekdesign/dependabot-ai-agent}"

command -v gh >/dev/null || { echo "Instale o GitHub CLI: brew install gh"; exit 1; }
gh auth status >/dev/null 2>&1 || gh auth login
[ -f .env ] || { echo "Rode na pasta do projeto (onde está o .env)"; exit 1; }

# Lê KEY=valor do .env, removendo comentário no fim da linha, espaços e aspas.
get() {
  { grep -E "^$1=" .env || true; } | tail -1 | cut -d= -f2- \
    | sed -E 's/[[:space:]]+#.*$//; s/^[[:space:]]+//; s/[[:space:]]+$//; s/^"(.*)"$/\1/; s/^'"'"'(.*)'"'"'$/\1/'
}

secret() {  # secret NOME_NO_GITHUB CHAVE_NO_ENV
  local v; v="$(get "$2")"
  [ -n "$v" ] || { echo "ERRO: $2 está vazio no .env"; exit 1; }
  printf '%s' "$v" | gh secret set "$1" --repo "$REPO"
  echo "secret   $1 ✓"
}

var() {  # só cria a variable se tiver valor no .env
  local v; v="$(get "$1")"
  if [ -n "$v" ]; then
    gh variable set "$1" --repo "$REPO" --body "$v"
    echo "variable $1 = $v"
  fi
}

echo "Configurando $REPO"
secret FIXER_GITHUB_TOKEN GITHUB_TOKEN
secret ANTHROPIC_API_KEY ANTHROPIC_API_KEY
secret SMTP_USER SMTP_USER
secret SMTP_PASSWORD SMTP_PASSWORD

for v in EMAIL_TO EMAIL_FROM SMTP_HOST SMTP_PORT REPOS REPO_AFFILIATION INCLUDE_FORKS \
         EXCLUDE_REPOS MIN_SEVERITY MAX_ALERTS BASE_BRANCH TEST_COMMAND MODEL_NAME ESCALATION_MODEL \
         NOTIFY_WHEN_CLEAN SKIP_DEPENDABOT_PRS MIN_ALERT_AGE_HOURS INCLUDE_DEV_ALERTS; do
  var "$v"
done

echo
echo "Pronto. Rode manualmente com:  gh workflow run dependabot-fixer.yml --repo $REPO"
