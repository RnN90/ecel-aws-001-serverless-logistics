#!/usr/bin/env bash
# Probes de leitura e STS para as roles CI. Nenhuma chamada de escrita ou exclusão.
set +x
set -euo pipefail

role="${1:?plan|deploy}"
case "$role" in
  plan|deploy) ;;
  *) echo "role de probe inválida" >&2; exit 3 ;;
esac
: "${ACCOUNT_ID:?}" "${STATE_BUCKET:?}"

report() {
  printf '%s\n' "$1"
  if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    printf '%s\n' "$1" >> "$GITHUB_STEP_SUMMARY"
  fi
}

expect_denied() {
  local description="$1" operation="$2"
  shift 2
  local error rc code="-" category="CLI não classificado" result="INCONCLUSIVO" reason="-"
  local envelope='^[[:space:]]*(aws: \[ERROR\]:[[:space:]]+)?An error occurred \(([[:alnum:]]+)\) when calling the ([[:alnum:]]+) operation:[[:space:]]*'
  local aws_code="" message="" lower=""
  local s3_action='not authorized to perform:?[[:space:]]+s3:getobject([[:space:]]|$)'
  local explicit='(with|due to|because of)[[:space:]]+an explicit deny in[[:space:]]'
  local implicit='because no[[:space:]]+([[:alpha:]-]+[[:space:]]+)*(policy|permissions boundary)[[:space:]]+allows[[:space:]]+the s3:getobject action'
  # Descartar stdout, inclusive credenciais STS. Nenhum trecho de stderr entra no relatório.
  if error=$(aws "$@" --region us-east-1 --output json --no-cli-pager --color off 2>&1 >/dev/null); then
    rc=0
    category="Sucesso inesperado"
    result="FAIL"
    reason="Chamada permitida"
  else
    rc=$?
    if [[ "$rc" -eq 254 && "$error" =~ $envelope && "${BASH_REMATCH[3]}" == "$operation" ]]; then
      aws_code="${BASH_REMATCH[2]}"
      message="${error#"${BASH_REMATCH[0]}"}"
      lower="${message,,}"
    fi
    case "$aws_code" in
      AccessDenied|AccessDeniedException)
        code="$aws_code"
        category="AccessDenied genérico"
        reason="O serviço recusou a chamada sem confirmar a policy"
        if [[ "$operation" != GetObject ]]; then
          result="PASS"
        elif [[ "$lower" =~ $s3_action && "$lower" =~ $explicit ]]; then
          category="Negação explícita"
          reason="A AWS informou Deny explícito para s3:GetObject"
          result="PASS"
        elif [[ "$lower" =~ $s3_action && "$lower" =~ $implicit ]]; then
          category="Negação implícita"
          reason="A AWS informou ausência de Allow para s3:GetObject"
          result="PASS"
        else
          reason="Sem diagnóstico de policy para s3:GetObject"
        fi
        ;;
      403|Forbidden)
        code="$aws_code"
        category="403 sem diagnóstico de autorização"
        ;;
      NoSuchKey|NotFound)
        code="$aws_code"
        category="Objeto inexistente"
        ;;
      NoSuchBucket|ResourceNotFoundException)
        code="$aws_code"
        category="Recurso inexistente"
        ;;
      ExpiredToken|ExpiredTokenException|InvalidClientTokenId|InvalidAccessKeyId|InvalidIdentityToken|IDPRejectedClaim|SignatureDoesNotMatch|UnrecognizedClientException)
        code="$aws_code"
        category="Credencial inválida ou expirada"
        ;;
      InvalidArgument|InvalidParameter|InvalidParameterValue|InvalidRange|ValidationError|ValidationException)
        code="$aws_code"
        category="Erro de parâmetros"
        ;;
      PreconditionFailed)
        code="$aws_code"
        category="Precondição não atendida"
        ;;
      *)
        case "${error,,}" in
          *"unknown options:"*|*"parameter validation failed"*|*"argument "*"required"*)
            category="Erro de parâmetros" ;;
          *"could not connect to the endpoint url"*|*"connection timeout"*|*"connect timeout"*|*"read timeout"*|*"ssl validation failed"*|*"failed to connect to proxy"*)
            category="Falha de conectividade" ;;
          *"unable to locate credentials"*|*"partial credentials found"*)
            category="Credencial inválida ou expirada" ;;
          *)
            if [[ "$rc" -eq 252 ]]; then
              category="Erro de parâmetros"
            elif [[ -n "$aws_code" ]]; then
              category="Erro de serviço não classificado"
            fi
            ;;
        esac
        ;;
    esac
  fi
  report "| ${description} | ${operation} | ${rc} | ${code} | ${category} | ${result} | ${reason} |"
  [[ "$result" == PASS ]] || return 3
}

report "### Isolamento da role ci-${role}"
report "| Sonda | Operação AWS | Exit CLI | Código AWS | Categoria | Resultado | Motivo |"
report "| --- | --- | --- | --- | --- | --- | --- |"
# Um AccessDenied genérico também pode indicar key ausente ou divergência do dono do bucket.
expect_denied "Foundation: leitura do state canônico" GetObject \
  s3api get-object --bucket "$STATE_BUCKET" --key foundation/aws/terraform.tfstate \
  --expected-bucket-owner "$ACCOUNT_ID" --range bytes=0-0 /dev/null

if [[ "$role" == plan ]]; then
  : "${ECEL_WORK:?}"
  token_dir=$(mktemp -d "${ECEL_WORK}/oidc-negative.XXXXXXXX")
  token="$token_dir/token"
  trap 'rm -f -- "$token"; rmdir -- "$token_dir"' EXIT
  if ! python3 -B scripts/pipeline.py oidc-token --out "$token" >/dev/null 2>&1; then
    report "| OIDC: subject lab-plan contra ci-deploy | - | - | - | Emissão de token | INCONCLUSIVO | Falha ao emitir token |"
    exit 3
  fi
  deploy_arn="arn:aws:iam::${ACCOUNT_ID}:role/ecel/ci/ecel-aws-001-ci-deploy"
  expect_denied "OIDC: subject lab-plan contra ci-deploy" AssumeRoleWithWebIdentity \
    sts assume-role-with-web-identity --no-sign-request --role-arn "$deploy_arn" \
    --role-session-name "negative-${GITHUB_RUN_ID:-local}" --web-identity-token "file://$token"
  rm -f -- "$token"
  expect_denied "STS: ci-plan contra ci-deploy" AssumeRole \
    sts assume-role --role-arn "$deploy_arn" --role-session-name "pivot-${GITHUB_RUN_ID:-local}"
fi

report "Restrições de escrita e exclusão: consultar as evidências de policy e simulação."
report "Probes reais de leitura e STS da ci-${role}: PASS"
