# Verificação da documentação e do cliente diário

Âmbito: organização do repositório, diagrama e utilização das interfaces existentes.
Não altera documentos, permissões, serviços, modelos, bases ou configurações do anfitrião.
O estado de produção continua em [PRODUCTION.md](PRODUCTION.md).

Atualização2026-11-04: guias e diagrama refletem a produção ativa, PIF central,
backup diário/SanDisk e rotação automática por papéis. O novo comando local
`portal-token` só mostra a credencial num terminal interativo; o teste dirigido
de saída não interativa passou sem ler ou emitir segredo. Nenhum token real foi
mostrado ao assistente. Os checks documentais e a consulta de saúde não submetem
jobs, descarregam modelos ou repetem a bateria E2E.

## Alterações

- README orientado ao uso diário, com endereços/perfis e distinção principal/QA.
- Guias Paperless/rotinas, índice documental e mapa dos módulos/responsabilidades.
- Arquitetura detalhada em SVG/PNG, visualizador com zoom e sequências Mermaid.
- Cliente `knowledge.operator`: referências locais a credenciais, REST e wrapper MCP.
- Ajuda como alvo predefinido do Makefile; comandos de perfis/links/estado.
- Verificador de ligações locais e inclusão dos diagramas no pacote de fontes.

## Verificação

Validação em 2026-11-01:

| Verificação | Resultado |
|---|---|
| `make test` | PASS: 51 testes unitários, 15 de integração não executados nesta alteração |
| `make lint` | PASS |
| `make diagrams` | PASS: SVG/PNG 1800×2100, inspecionados visualmente |
| `make docs-check` | PASS: 34 documentos atuais, ligações locais verificadas e zero falhas |
| `make help`, `make profiles`, `make status` | PASS na instalação atual |
| REST autenticado `main` / `ai-generic` | PASS: um domínio autorizado em cada identidade |
| MCP stdio pelo novo wrapper, SDK real | PASS: nove ferramentas e descoberta funcional nos dois perfis |
| MCP domínio não autorizado | PASS: acesso recusado nos dois perfis |
| Pesquisa lexical sintética por REST/MCP | PASS no genérico; dez resultados REST |

Os testes novos cobrem transporte privado, referências exclusivas de credenciais,
permissões/symlinks de ficheiros, rejeição de redirects sem expor respostas,
credenciais fora dos argumentos MCP, ambiente sem password writer e inicialização
sem sobrescrita. O cliente foi testado contra os serviços existentes sem mocks
na verificação REST/MCP; os mocks unitários só exercitam as falhas de transporte.
Não foi executada nova inferência nesta alteração documental.
O detalhe sanitizado da verificação local está em
`local/operator/client-verification.private.json`; logs MCP privados ficam no mesmo diretório.
O inventário de metadados Paperless foi lido pela API sem alterar configurações:
nove tags, cinco tipos, quatro campos e workflow de revisão ativo. Não foram
incluídos nomes de documentos, OCR, credenciais ou dados pessoais neste guia.

A preparação de perfis só referenciou os ficheiros privados existentes (0600).
Nenhum token foi colocado no README, comandos ou configuração MCP emitida.
Os documentos de desenho anteriores foram preservados em `history/`.


Atualização 2026-11-02:58 testes unitários passaram após hardening do reconciler
entre domínios e do logging; os 15 testes de integração antigos ficaram excluídos.
Novos ensaios reais de restauro, falhas e isolamento estão em PRODUCTION_CUTOVER.md.
SVG/PNG incluem SHA-256 do layout; docs-check recusa assets desatualizados, mesmo
com dimensões iguais. O conteúdo privado permanece excluído dos fontes.

Atualização2026-11-03:72 testes unitários/15 integrações históricas excluídas.
Inclui negação antecipada dos drivers antigos que apontavam para18080 após a
migração e dez casos do guard de número de série. O negativo real do driver
histórico foi recusado antes de fixtures/HTTP/containers. Não foi uma regressão:
é o comportamento esperado para proteger o arquivo de produção.
Office passou consulta real REST/MCP com inferência GPU e SQL inalterado;
extração de factos permanece PARTIAL. Não repetir testes já aprovados sem uma
mudança ou falha concreta que justifique a repetição.

Extensão P2 v2: verificação local dirigida do código novo,12testes novos PASS e
sete regressões diretamente relacionadas PASS; não se repetiu o conjunto E2E ou
inferência. Dois templates, doze schemas/mappings e seis argumentos passaram
verificação estática com os hashes preservados. Artefactos/limites em
[PIF_ONBOARDING_V2.md](PIF_ONBOARDING_V2.md). Não se aplicou o código candidato.
