# Changelog

## 0.3.0 — candidata à primeira release versionada

- Arquivo central Paperless com OCR português, PostgreSQL existente e HTTPS privado.
- Catálogo independente de domínios; modelos home e personal, migrações e permissões.
- PIF central, processors tipados, embeddings locais1024 e pesquisa com fontes.
- REST/MCP autenticados, propostas/revisão humana e inventário separado de evidência física.
- Inferência NVIDIA isolada, modelos/digests fixos e falha fechada sem fallback cloud.
- Backup cifrado coordenado, SanDisk, restauros verificados e credenciais PIF autorrotacionadas.
- Guias diários/Paperless e diagrama detalhado; CI, artefactos imutáveis e promoção explícita.

Limite atual: o ensaio integral83páginas atingiu o orçamento LLM1800s e foi
cancelado após retries. Suporte configurável3h/retoma está em coordenação PIF.
Não é uma certificação E2E integral. A cobertura factual permanece sujeita a
revisão; consultar o relatório e o incidente009 antes de uma release estável.

Os pacotes anteriores em `dist/` são handoffs de fontes sem histórico Git,
preservados localmente. Não se inventam commits retroativos.
