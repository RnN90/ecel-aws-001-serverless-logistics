# Política de segurança

## Como relatar

Relate vulnerabilidades de forma privada pelo [GitHub private vulnerability reporting](https://github.com/RnN90/ecel-aws-001-serverless-logistics/security/advisories/new) deste repositório. Não publique detalhes, credenciais ou evidências sensíveis em Issues ou Pull Requests.

## Escopo

Documentação de design do AWS-001. Ainda não há infraestrutura, aplicação ou credenciais neste repositório. Operações AWS dependem de identidade dedicada, região e orçamento aprovados.

## Princípios

- Somente dados sintéticos.
- Credenciais, Terraform state e plans com secrets nunca são versionados.
- Findings e exit codes brutos permanecem visíveis; exceções exigem aprovação explícita, escopo e prazo.
- A baseline **1.0.0 candidate** não constitui suporte de produção.

Consulte os [Security Standards do ECEL](https://github.com/RnN90/ecel/blob/main/docs/ENGINEERING_STANDARDS.md#security-standards).
