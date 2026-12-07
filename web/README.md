# Frontend do AWS-001

SPA em React, TypeScript, Vite e Tailwind CSS. Pertence só a este LAB: não depende de outro repositório nem de outro Deploy.

| Diretório | Conteúdo |
| --- | --- |
| `shared/` | Interface, contratos, cliente HTTP, polling e testes. Byte a byte igual no AWS-001 e no AZURE-001 |
| `provider/` | Identidade e rota de envio deste LAB |

Login pelo Cognito (Authorization Code com PKCE). O identity pool entrega credenciais temporárias, e o SDK oficial assina cada chamada com SigV4. A aplicação lê `config.json`, público e gerado pelo Deploy.

## Envio de eventos

- O 202 só indica aceitação. A tela confirma o evento quando o `event_id` aparece no histórico, com polling de até cerca de 30 s.
- Todo retry reenvia o mesmo corpo, inclusive `event_id` e `occurred_at`. O evento sem desfecho fica na aba e sobrevive a reload e novo login.
- Outro evento na mesma sequência aparece como conflito, e reenviar não é oferecido.

## Acesso e limites

- **Usuários:** não há autocadastro. O operador cria a conta com senha temporária, e o Cognito exige a troca no primeiro login.
- **Sair:** encerra a sessão do navegador e do Cognito. Credenciais AWS já emitidas podem valer até expirar, em no máximo 1 h.
- **Sem WAF:** o CloudFront só serve arquivos estáticos públicos por GET e HEAD. Permanece o risco de abuso de tráfego e custo. As exceções AWS-0011 e AWS-0132 do Trivy vencem em 28/12/2026 e, sem renovação, passam a bloquear também o Cleanup.

## Comandos

`make web`, na raiz do repositório, instala pelo lockfile, consulta advisories, verifica tipos, executa os testes e gera `web/dist`. O Quality usa o Bun 1.4.4, conferido por SHA-256.
