# KNOWLEDGE-GENERIC-PAGES-005 — proveniência genérica multipágina

Ownership: Knowledge Platform, não core PIF. O processor document_ai1.0.0 foi
validado apenas no perfil single-page-ai-v1. A preparação para original_pages
revelou evidence.page=1 nas instruções e no filtro do plugin. Publicações antigas
mantêm-se imutáveis; não foram substituídas no registry.

A correção fornece physical_page no contexto mediado, exige a mesma página no
plugin e preserva source_id/revision por página. Regressão com página2 aceita o
facto correto e rejeita página1 incorreta e valor inventado.

A primeira release de teste1.0.1 adicionou também evidence estrita no provider.
O PDF nativo sintético revelou uma quote que só diferia em whitespace das quebras
de linha extraídas. PIF recusou llm_evidence_not_in_source, sem ativar destinos.
O run de ensaio foi cancelado pela API oficial e preservado para auditoria.
Não foi uma falha PIF nem se alterou o seu validador.

1.0.2 mantém JSON Schema e alinhamento mediados; o plugin isolado valida página,
sujeito/valor e mapeia quote para um intervalo contínuo da página, tolerando apenas
whitespace. O Typed Output persiste o intervalo literal original, sem reescrever
a fonte. Esse é o mecanismo de validação de domínio; não se aceitam citações
inventadas nem se transfere a escolha de páginas/tabelas para o modelo.

Artefacto1.0.2 SHA256:
5f7af8dd91b271e663c7c4932aecc41c6c668c3104abcd70d9ca7190f3fae3c6.
scripts/e2e_native_pdf.py executa a regressão com Paperless real, PDF original de
duas páginas sem archive, PIF0.4.1 imutável, IA GPU e uma base sintética independente.
Estado efetivo do ensaio em local/e2e_real/native_pdf.json ou erro privado;
construção/publicação isoladas não equivalem a aprovação do percurso completo.
