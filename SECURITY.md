# Segurança

Este é um repositório privado. Reporta falhas ao proprietário por um canal
privado com passos sintéticos reproduzíveis. Não anexes contratos, OCR, respostas
pessoais, credenciais ou logs sem sanitização a issues/PRs.

As fontes aplicam autenticação, domínios separados, verificação de ACL no
Paperless e inferência local sem fallback cloud. A proteção Git por allowlist e
assinaturas complementa a revisão; não é garantia de deteção de todos os segredos.

CI não recebe documentos, tokens PIF/Paperless/PostgreSQL ou chaves do anfitrião.
O deploy de produção é uma promoção local aprovada de um artefacto imutável.
O GitHub não obtém acesso à tailnet, Docker socket ou credenciais de produção.

Não implementar SQL arbitrário de LLM, desativar autenticação, expor serviços
internos ou contornar os gates `succeeded`/proveniência/GPU. Falhas de PIF devem
ser coordenadas com o seu owner; não alterar internals no consumidor.

Ver [segurança operacional](docs/SECURITY.md) e
[backup/recuperação](docs/BACKUP_RESTORE.md). Findings das dependências e os seus
limites permanecem documentados; CI verde não significa ausência de vulnerabilidades.
