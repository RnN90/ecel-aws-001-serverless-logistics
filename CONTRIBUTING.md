# Contribuir com o AWS-001

Este repositório mantém o cenário, as decisões e, nas próximas etapas, a infraestrutura, a aplicação e os desafios do AWS-001. Padrões globais pertencem à governança; módulos reutilizáveis pertencem ao catálogo de módulos.

## Fluxo

1. Abra uma Issue descrevendo o requisito concreto, o consumidor e o critério de aceite.
2. Trabalhe em uma branch curta (`feat/`, `fix/`, `docs/` ou `refactor/`).
3. Abra um Pull Request preenchendo o template: motivação, validação, segurança, custos e Rollback.
4. A integração em `main` é feita por squash merge, com mensagem no padrão Conventional Commits.

## Validação

Nesta etapa de Architecture Design, revise a consistência do cenário, das hipóteses e das referências. Hipóteses só se tornam decisões por meio de ADRs aprovados. Nenhuma operação cloud é executada sem identidade, região e orçamento aprovados.

## Padrões

Siga os [Engineering Standards](https://github.com/RnN90/ecel/blob/main/docs/ENGINEERING_STANDARDS.md) e a [política de documentação](https://github.com/RnN90/ecel/blob/main/docs/LANGUAGE_POLICY.md): prosa em PT-BR com terminologia técnica em inglês. Nunca versione credenciais, Terraform state, dados reais ou evidências privadas.
