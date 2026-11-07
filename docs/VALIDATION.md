# Validação histórica — 30 e 31-10-2026

Este documento preserva a bateria inicial sintética. **Não representa o estado
atual.** O relatório vigente é [E2E_VALIDATION_REPORT.md](../E2E_VALIDATION_REPORT.md),
incluindo PIF real, LLM/GPU local, documentos privados, generic e restauro posterior.
Não repetir o restauro legado descrito abaixo: foi desativado por criar um segundo
servidor. Seguir [BACKUP_RESTORE.md](BACKUP_RESTORE.md). Estado Serve antigo é apenas
uma observação histórica e não determina portas livres nem conectividade atual.

Implementação funcional em laboratório descartável, com documentos sintéticos.
Não é uma instalação na instância PostgreSQL pessoal nem uma publicação Tailscale.

| Fase | Demonstrado | Pendência/limite |
|---|---|---|
| M0 | Missão/starter integral, preflight, sysworkspace/PIF, auditoria, contratos | .git protegido impede inicialização/commits |
| M1 | Paperless 3.4.0 real/API v10, quatro PDFs, OCR português de imagem, permissões, versões, taxonomia/workflow | Produção e Fedora rootless não aplicados |
| M2 | Catálogo, home e sample em bases separadas, migrações/checksums, roles, modelos, views e histórico | Dados e divisões reais por registar |
| M3 | Opt-in+owner+ACL, duas rotas, reconciliação/backfill, idempotência, outbox, revogação/limpeza | Varredura paginada completa; sem cursor incremental otimizado |
| M4 | Modelo local real, pgvector/FTS/híbrida, evidência, propostas e revisão/conflitos | Extração por padrões; sem síntese/extração LLM geral |
| M5 | REST/OpenAPI autenticados, UI, MCP stdio/HTTP com clientes oficiais e isolamento | UI sem inspeção visual por limitação da sessão |
| M6 | Contratos, adaptador injetável e backlog recuperável perante PIFUnavailable | Runtime/API PIF não publicados; integração real pendente |
| M7 | Segundo domínio sem mudar motor, backup/restauro completo isolado, plano Serve privado | Sem teste entre dispositivos nem destino offsite pessoal |

## Testes

```sh
PDKP_LAB_DB=yes PDKP_E2E=yes .venv/bin/pytest -q
```

Bateria: 7 unitários, 5 PostgreSQL reais, 1 pg_dump/pg_restore,
3 REST/MCP reais e 3 fluxos ponta a ponta. Resultado: `19 passed in 81.15s`.
Output em local/acceptance-results.log. Ruff: `All checks passed!`; sintaxe JS por
`node --check web/app.js`; dependências por `uv lock --check`.

Versões observadas: PostgreSQL 18.4, pgvector 0.8.2, cliente pg_dump 18.6,
Paperless X-Version=3.4.0/X-Api-Version=10. O Tesseract do serviço lista por.
O PDF raster tem apenas imagem: o OCR recuperou 416 caracteres incluindo
FORNO-PT-80 e texto português acentuado. Os PDFs são gerados pelo projeto.

Cobertura real:

- Aprovação + owner + ACL + destino; veto de sensível mesmo com tag correta.
- Repetir sync não duplica fontes/chunks; nova versão real via update_version
  oculta a anterior e remove termos antigos. Páginas desconhecidas ficam nulas.
- Duas rotas autorizadas; revogar home preserva sample. Retirar permissão do leitor
  oculta antes da reconciliação mesmo quando sync continua autorizado.
- Eliminação/trash real oculta e purga. Parar Paperless causa 503/falha fechada;
  reiniciar e reconciliar recupera. Nenhum webhook é necessário à correção.
- PIFUnavailable deixa failed/tentativa auditável; indexação local recupera e
  trabalhos obsoletos ficam superseded. Não há endpoint PIF simulado.
- Movimento sem duplicar equipamento, manutenção histórica, ligações a materiais,
  divisões e fontes. Confirmar/rejeitar, conflito e substituição humana explícita.
  Inventário adotado sobrevive à revogação, com proveniência outdated.
- Runtime sem DDL, alteração/apagamento de auditoria/migrações ou ligação à outra
  base. Revisão de catálogo nova/desativação bloqueia processos API com config antiga.
- REST/MCP rejeitam anónimos e outro domínio. MCP não tem SQL. Fontes são validadas
  pelo JSON Schema do starter. Conteúdo documental é tratado como dado não confiável.

Vetores artificiais aparecem apenas no teste SQL da constraint de dimensão.
A pesquisa demonstrada usa pesos públicos reais Model2Vec de 256 dimensões,
SHA256 verificado: 14b5eb39cb4ce5666da8ad1f3dc6be4346e9b2d601c073302fa0a31bf7943397.

## Avaliação de pesquisa

Dois documentos home, dez perguntas com referências exatas e paráfrases:

| Modo | Recall@1 | Recall@5 | MRR |
|---|---:|---:|---:|
| Lexical | 0,90 | 0,90 | 0,90 |
| Semântico | 0,90 | 1,00 | 0,95 |
| Híbrido | 1,00 | 1,00 | 1,00 |

Médias observadas cerca de 0,25–0,40 s/consulta, com ACL live. Ranks e tempos em
local/evaluation.json. A lexical falhou uma paráfrase sobre detergente; a semântica
colocou a garantia de 36 meses em segundo; a fusão corrigiu ambos. Este corpus
pequeno não demonstra qualidade geral. Também se observou o limite FTS português
manutenção/manutenções. Medir dados autorizados reais antes de escalar/modelar HNSW.

## Restauro completo

`python -m scripts.lab_full_restore` fez snapshot frio de quatro DBs, quatro
diretórios Paperless e configuração; cifrou, autenticou e verificou hashes;
restaurou noutro PostgreSQL/Valkey/Paperless descartável, com bases/volumes novos.
Comparou pela API quatro documentos visíveis, SHA256 do PDF, OCR português e
pesquisa híbrida com contas SELECT-only. Resultado em local/full-restore-result.json.
O ambiente restaurado é removido após sucesso; os snapshots ficam privados locais.
Não foi escolhido nem alterado qualquer destino externo pessoal.

## Limites concretos

- Produção exige autorização/DSNs seguros, roles/owner revistos, identidades e
  divisões reais. Bases pessoais e rede permanecem intactas.
- Serve status lido de forma sanitizada: sem listeners/Funnel naquela observação.
  Não se fizeram alterações Serve/ACL/Proton/firewall ou testes entre dispositivos.
- pet-desktop não reportou sessão pronta; windows falhou no compositor. IAB não
  disponível e inventário de browsers vazio. UI validada por HTTP/CSP/sintaxe JS;
  não se afirma navegação ou validação visual da interface.
- git init falha com `.git/hooks/: Read-only file system`. Não há commits;
  não se contornaram permissões nem se desativaram hooks/assinatura YubiKey.
- PIF real, cópia externa e deployment privado continuam pendentes; não são dados
  como concluídos por documentação ou por testes offline.
