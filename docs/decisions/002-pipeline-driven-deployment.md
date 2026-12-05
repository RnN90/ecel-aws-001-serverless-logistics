# ADR-002 do LAB — Pipeline-Driven Infrastructure Deployment

**Direcionamento do owner em 01/12/2026; arquitetura IAM aprovada (DECISION-05).** Riscos residuais aceitos temporariamente: ausência de segregação entre duas pessoas, Deployment Role compartilhada entre apply e cleanup, outros workflows autorizados no mesmo environment e criação de execution roles dentro da boundary. Substitui o deployment local por Permission Set humano, que havia sido preparado como alternativa (B4). Detalha e corrige a ADR-001 no ponto "com novos plans": o apply usa exclusivamente o saved plan revisado.

## Decisão

Plan, apply, destroy plan e destroy oficiais do LAB acontecem somente no GitHub Actions, com:
- OIDC e Quality Gates;
- state remoto exclusivo (`labs/aws-001/lab/terraform.tfstate`, lock nativo);
- aprovação humana.

Não existe deployment local alternativo, nem fallback silencioso quando a pipeline falha.

| Responsabilidade | Onde |
| --- | --- |
| Código da aplicação e do Terraform, testes offline, fmt/validate, mock tests, validações locais e desenvolvimento dos workflows | Engenharia local |
| Quality Gates, federação, plan oficial, aprovação, apply, aceite, destroy plan, aprovação do teardown, cleanup e reconciliação | CI/CD |
| Bootstrap administrativo, aprovações, desafios hands-on, troubleshooting, alterações intencionais durante os exercícios e recovery excepcional | Operações humanas |

O drift intencional criado nos exercícios não é reconciliado automaticamente. O cleanup reporta resíduos e exige reconciliação humana.

## Identidades

| Identidade | Uso | Escopo |
| --- | --- | --- |
| `personal-admin` → `OrganizationAccountAccessRole` (sessão `ecel-platform-admin`) | Bootstrap da federação: OIDC Provider, roles CI, boundary e bucket de plans | Root administrativo privado; a pipeline nunca o aplica |
| `ecel-aws-001-ci-plan` | Plan, destroy plan, aceite e reconciliação | Leitura dos recursos do LAB, leitura do state, lockfile, escrita de bundles de plan e preflight P1 |
| `ecel-aws-001-ci-deploy` | Apply e destroy de saved plans aprovados | Matriz B4: boundary obrigatória, PassRole só para Lambda, key exclusiva; lê e descarta bundles |
| `ECEL-AWS-001-Exercise` (`ecel-operator`, MFA, PT1H) | Desafios | Invocação SigV4, logs, dados, filas e redrive de DLQ; nenhuma criação ou IAM |
| Execution roles do LAB | Runtime Lambda | Boundary `/ecel/ecel-aws-001-workload-boundary` |

Apply e cleanup usam a mesma role (`ecel-aws-001-ci-deploy`): é uma simplificação proporcional ao primeiro LAB, porque os dois operam sobre o mesmo conjunto de recursos.
- **Existe segregação** por workflow (`deploy.yml` × `cleanup.yml`), por environment (`lab-deploy` × `lab-cleanup`, cada um com subject próprio na trust) e por aprovação humana separada.
- **Não existe segregação de permissões IAM** entre apply e destroy: a sessão assumida em `lab-deploy` também pode excluir recursos do LAB, e a de `lab-cleanup` também pode criá-los. As permissões valem durante toda a sessão (até 1 h), independentemente do job que a pediu.
- O controle efetivo é o saved plan: o job aplica somente o plan revisado e verificado, e o `deploy` recusa plan com `delete`.
- O desenho **não** é isolamento completo entre deployment e cleanup. Uma role dedicada ao destroy só será criada se houver necessidade demonstrada (por exemplo, recursos que o destroy precise e o apply não).

## Trust

As condições exigem:
- `aud = sts.amazonaws.com`;
- `sub` exato no formato imutável do GitHub, que inclui os IDs do owner e do repositório: `repo:<owner>@<owner_id>/<repo>@<repo_id>:environment:<environment>`.

Não há wildcard. Jobs sem environment, inclusive os de `pull_request`, recebem outro `sub` e são recusados. A restrição de branch fica no próprio environment, que aceita só `main`.

## Saved plans

O repositório é público, então plans e saídas completas nunca vão para artifacts ou logs. O bundle é composto por:
- o plan;
- o pacote;
- o manifest (repositório, commit, workflow, run, Terraform, lockfile, backend e SHA-256);
- o resumo sanitizado.

Ele segue para o bucket privado `ecel-ci-plans-<conta>-us-east-1`:
- SSE-KMS com CMK;
- lifecycle de 1 dia;
- gravação condicional (`If-None-Match`), sem sobrescrita;
- leitura restrita às roles CI.

O apply verifica o SHA-256 e o manifest, regenera o resumo a partir do plan a aplicar e o compara byte a byte com o resumo aprovado, aplica somente esse plan e descarta o bundle. A bucket policy recusa `PutObject` sem `If-None-Match`, e a key policy da CMK nega uso criptográfico fora das roles CI. O Terraform também recusa um plan que ficou obsoleto porque o state mudou.

## Revisão do plan

O resumo publicado tem endereços, tipos e ações e, para cada role IAM criada ou alterada, a trust policy e a permissions boundary (antes e depois, em alterações), com o ID da conta mascarado. Uma role sem a workload boundary do LAB reprova o plan antes da aprovação. A revisão humana do plan não substitui a análise automatizada de segurança (TFLint/Trivy).

## Consequências

- **Rerun:** depois de um apply parcial, falho ou cancelado, o plan obsoleto é descartado. Não há retry cego; um novo dispatch gera novo plan e nova revisão.
- **Validade:** um plan vale por no máximo 4 h. O lifecycle do LAB é sob demanda (04/12/2026): sem `starts_at`, janela ou expiração; o LAB fica provisionado até o owner disparar o cleanup, sem destruição automática.
- **Concorrência:** deploy e cleanup compartilham o concurrency group, sem cancelamento.
- **Lock:** o lock nativo do S3 permanece, e nunca há `force-unlock` automático.
- **Aprovação:** o owner é hoje o único aprovador, sem *Prevent self-review*. A aprovação registra decisão humana, mas não há segregação entre pessoas nem four-eyes principle.
- **Outros workflows:** a trust identifica repositório e environment, não o arquivo do workflow. Qualquer workflow que chegue à `main` e declare o mesmo environment recebe o mesmo `sub`. A mitigação é a revisão do PR, a restrição do environment à `main`, os reviewers de `lab-deploy` e `lab-cleanup` e o escopo somente leitura e de escrita de bundle da Plan Role.
