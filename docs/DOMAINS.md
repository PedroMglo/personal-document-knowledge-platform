# Domínios e extensibilidade

Cada domínio tem base lógica e credenciais próprias, adaptador, migrações,
política de encaminhamento, modelo/dimensão/revisão e capacidades. O catálogo
knowledge_control guarda referências e histórico, não textos. Não existem FKs
entre bases; os IDs Paperless são referências externas verificadas pela API.

Registry v1: config/domains.example.yaml ou config/domains.ai.example.yaml;
contrato gerado em contracts/domain-registry-v1.schema.json. O exemplo AI inclui
home e personal/generic, exigindo revisão de owners, bases, tags e bindings.
O adaptador generic foi executado no laboratório em sample_knowledge e numa
segunda base de IA independente, e2e_generic_5d2c7a06, com PIF, factos tipados,
pgvector e revisão documental. Não existe schema core nessa base, verificado
por SQL. O mesmo router, indexador, REST e MCP operam nessas bases sem
condições `if domain == home` no núcleo.

Onboarding de um domínio:

1. Definir propósito, sensibilidade, owner(s) Paperless, aprovação e destino.
   Fontes técnicas são o perfil por defeito. Fontes financeiras/pessoais restritas
   exigem sensitivity=restricted, allow_restricted=true, etiqueta Sensivel/Restrito
   obrigatória e aprovação própria distinta de Indexacao/Aprovada. Rever/Indexacao
   continua veto. Essas fontes não entram no domínio técnico da casa por associação
   ao mesmo imóvel. Criar contas de fonte/leitor específicas para o domínio.
2. Gerar/rever plano de base e roles na instância existente. Não executar sem
   autorização do owner. Escolher referências de ambiente para runtime e migrator;
   o código valida que o dbname coincide com database no registry.
3. Escolher `generic` para documentos/pesquisa/propostas ou um DomainAdapter
   registado em knowledge.adapters. Um modelo estruturado novo implementa
   migrations(), propose() e capabilities(). Lógica da casa está em home.py e
   HomeAdapter; o motor não conhece divisões nem modelos de equipamento.
   Pacotes locais aprovados podem publicar o entry point pdkp.domain_adapters
   (`nome = pacote.modulo:ClasseAdapter`), sem editar o núcleo. Migrações externas
   recebem namespace do adaptador e checksums. Não se carregam URLs ou módulos
   fornecidos por documentos; os dois adaptadores incluídos são os ensaiados.
4. Aplicar extensões apenas quando necessárias ao adaptador. Os dois adaptadores
   atualmente implementados usam pgvector e FTS; um adaptador sem pesquisa vetorial
   deve declarar a sua própria migração e capacidades. Não se afirma já existir
   um perfil text-only sem pgvector.
5. Aplicar migrações com a credencial de migração na base explicitamente declarada:
   `knowledge migrate --apply`. Só depois conceder os grants de runtime revistos.
   Registar o catálogo com runtime corretamente autorizado. Na primeira instalação
   o migrator pode ser usado apenas nesse comando de bootstrap, nunca no servidor.
6. Conceder objeto Paperless às contas de sincronização e aos leitores, atribuir
   tags requeridas + aprovação humana e executar backfill com sync. Não reimportar
   os originais para cada domínio.
7. Emitir tokens por identidade, com domínios/escopos mínimos. Verificar que a
   identidade de home não consulta o novo domínio, mesmo conhecendo o ID documental.
8. Acrescentar a base ao plano de backups e ensaiar restauro, revogação e remoção.

Com IA, configurar ainda o processor generic ou especializado, contratos typed
e binding PIF por domínio; usar sync --mode pif. O perfil archive-pages-ai-v1
precisa de PDF arquivado com páginas verificáveis. single-page-ai-v1 só aceita
uma página comprovada. paperless-original-pages-ai-v1/PIF0.4.1 usa original_pages
explicitamente para PDFs nativos com texto, mesmo sem arquivo OCR; passou com
duas páginas e evidência física. Não usar texto sem paginação como se fossem
páginas nem assumir fallback automático entre perfis. O perfil PIF 0.5 por fonte removeu o limite agregado da coleção no percurso
validado com duas fontes de 144 páginas, mantendo os caps por documento e
contratos explícitos de formato. Datasets congelados permitem recovery e
revogação/update independentes. Isto não elimina os limites de uma única fonte
nem certifica combinações arbitrárias de formatos. Ver
[PIF_0_5_VALIDATION.md](PIF_0_5_VALIDATION.md) e [PIF_INTEGRATION.md](PIF_INTEGRATION.md).

Generic expõe /facts e revisão separada em ingestion.documentary_reviews. O
registo da PIF é imutável e permanece proposto; a decisão humana corrente depende
do run/fingerprint e da autorização live. GET /facts por defeito só inclui
confirmed, state=any inclui propostas/conflitos. Confirmar documentalmente não
significa confirmar instalação física. O MCP get_domain_documentary_facts não
contém pressupostos de habitação.

IDs de domínio e destino são estáveis. Modificar política/modelo/perfil/capacidades
exige route_revision superior; o catálogo recusa substituir silenciosamente a
configuração na mesma revisão. Mudar a base associada requer uma migração explícita,
não trocar uma variável de runtime. Desativar retira descoberta e acesso. Os dados
derivados antigos podem ser purgados pelo owner segundo retenção aprovada.

Esquemas da casa: a migração 001 do starter foi preservada. 002 acrescenta estados,
proveniência, revisão, movimentos, factos e validação de dimensão. core contém
registos canónicos; schemas por divisão têm cinco views filtradas pelo UUID estável.
Repetir o registo é idempotente dentro da mesma propriedade. Colisões com schemas
externos, pg_*, information_schema e nomes de serviço são recusadas. Criar divisão
é uma operação de migração; os agentes não recebem DDL. Uma view não substitui ACL.

No laboratório, tests/test_postgres.py e tests/test_paperless_e2e.py demonstram
schemas por divisão, inventário, movimento/histórico, duas bases e duas rotas para
a mesma fonte com revogação independente. Não foram criados domínios especulativos
na instância pessoal.
