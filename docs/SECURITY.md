# Modelo de segurança

Produção2026-11-04: perfis runner/verifier distintos, quatro diretórios por papel
montados RO, tokens relidos por ciclo e rotação automática PIF7dias/48h/grace15min.
O verificador usa auditoria oficial completa por run; succeeded, GPU/digests,
destinos/SQL e ACL atual são condições cumulativas de ativação. O runtime Ollama
da plataforma não tem rede externa; o relay loopback admite só dois modelos
fixados e GPU obrigatória, sem CPU/cloud/download de fallback.

A PIF0.6 é uma candidata local revista, não uma nova release pública assinada.
O advisory PIF-SEC-2026-001 e a mitigação do sandbox foram revistos; o scan da
imagem mantém9CVEs Debian HIGH sem correção nessa distribuição. Não se declara
scan limpo. As versões antigas0.4/0.5 não são fallback de produção. O estado e
os hashes finais estão em [execução atual](PRODUCTION_EXECUTION_20261104.md).

Identidades humanas, de integração e de agentes são distintas. Tokens aleatórios
de pelo menos 32 bytes são entregues pelo operador e apenas SHA256, expiração,
escopos e domínios ficam no ficheiro 0600. A API recarrega esse ficheiro em cada
pedido: desativação imediata sem restart. Nunca se aceita identidade vinda de
headers de proxy. Uma futura implementação OIDC pode substituir authenticate;
nenhum IdP global é requisito atual.

Cada identidade tem uma referência a um token Paperless dedicado, guardado no
ambiente do serviço. O leitor de conhecimento nunca recebe esse token. Na
produção criar utilizadores Paperless sem superuser, com view_document/view_tag
e permissões por objeto necessárias. O token de sincronização tem acesso apenas
a fontes aprovadas. Tags são política de elegibilidade, nunca ACL: exigem owner
autorizado, aprovação humana distinta e ausência das etiquetas de veto.

Antes de ler chunks ou calcular ranking, a API enumera apenas metadados locais,
interseta rotas ativas e confirma cada fonte com o token Paperless do chamador.
Conteúdo ou metadados diferentes da versão indexada tornam a fonte invisível.
Falhas de autorização/conectividade fecham a consulta com 503 ou resultados
vazios. Não há cache de permissões. A leitura SQL volta a comparar a versão
verificada para impedir servir uma versão substituída entre a verificação e o
SELECT. O custo atual é O(documentos autorizáveis), limite de 1000 fontes e
20 segundos para verificar ACL; é uma limitação deliberada, a medir antes de escalar.

Permissões mudadas depois da última verificação são um limite temporal de
qualquer consulta remota; não se promete atomicidade distribuída com Paperless.
Cada próxima consulta volta a verificar. Reconciliação bloqueia a rota no catálogo
antes de substituir/purgar índices; alterações numa rota não revogam outra.

Factos confirmados são adotados explicitamente pelo domínio/inventário e têm
permissões desse domínio. São distintos dos excertos documentais: a remoção da
fonte conserva o inventário, marcando a proveniência indisponível/desatualizada.
Não confirmar dados que o domínio não possa conservar sob esta política.
Propostas e evidências continuam sujeitas à ACL documental live.

Runtime SQL não é owner, superuser nem pode DDL, alterar migrações, editar/apagar
auditoria ou ligar a outra base. O laboratório testa essas propriedades. As roles
de produção são criadas por plano explícito e autorização do owner do PostgreSQL.
Não entregar DSNs aos agentes; escopos read/review/write/admin são verificados
independentemente. Schemas de divisão são organização e views, não fronteiras ACL.

Webhooks requerem segredo próprio e só recebem ID positivo: URLs, texto e destino
não são aceites. A API Paperless só é chamada na origem configurada pelo operador,
sem redirects, sem URLs de paginação externas ou proxy de ambiente. Não existe
executor SQL nem instruções LLM provenientes dos documentos. Excertos saem com
untrusted_document_content=true; a UI usa textContent e CSP, nunca HTML de fontes.

API/MCP ficam em loopback. Rate limit: 120 pedidos/min/identidade por processo;
instalar gateway partilhado antes de múltiplos workers. Limites de paginação,
statement_timeout e connect_timeout são obrigatórios. Logs não incluem tokens,
corpo documental ou erros SQL brutos. Não há CORS permissivo nem cookies de login.

PDFs privados, dumps, modelos, logs e segredos ficam em local/ ignorado. Backup
AES-256-GCM autentica o arquivo antes de extrair; chaves têm 0600 e devem existir
fora do disco primário. Um backup no mesmo disco não constitui cópia externa.

## Gate de sandbox PIF recebido em2026-11-03

A coordenação007 reporta PIF-SEC-2026-001 na política antiga de metadados do
sandbox, corrigida na candidata0.6.0 com seccomp default-deny. Não promover
PIF0.4/0.5 como sandbox segura para código/parser não confiável. Os ensaios já
registados não são uma exceção nem certificação de produção. Novos processamentos
dependem da revisão dos artefactos corrigidos e compatibilidade dos processors.
Knowledge mantém o reconciler de produção desligado e não altera o núcleo PIF.
O novo controlo central foi criado pelo owner PIF por autorização separada;
API/worker, identidades e recorrência continuam sujeitos aos gates P1/P2/P3.
