# Produção e ambientes de validação

O uso diário não depende dos clones QA. Estes preservam provas e dados isolados;
não devem ser promovidos para produção nem arrancados por aproximação do nome.

| Ambiente | Componentes concretos | Acesso e finalidade |
|---|---|---|
| Produção | `pdkp-production-paperless-1`; API/MCP/reconciler `pdkp-production`; PostgreSQL pessoal existente5432 | Paperless18080, API18081, MCP18082 e HTTPS privado8444–8446 |
| Prova central final | `pdkp-lab-postgres-1`, `pdkp-restore-v4-broker-1`, `pdkp-restore-v4-paperless-1` | PostgreSQL QA55439 e clone Paperless18090; projetos `knowledge.qa008.*.fecab8b5` |
| Gateways temporários da prova | `pdkp-central008-api`, `pdkp-central008-mcp` | Loopback18360/18361; criados e retirados pelo verificador |
| Restauros históricos | Outros containers `pdkp-restore-*` e `pdkp-production-restore-*` | Parados e preservados; vários reservam18090 e não têm as mesmas contas/dados |

Antes de retomar uma prova, conferir o estado privado do caso, container, base,
conta de fonte e IDs aprovados. Uma porta igual não identifica o mesmo arquivo.
Usar a API com a conta de teste esperada, confirmar a enumeração completa e a
visibilidade autorizada; uma recusa não deve ser contornada com credenciais mais
amplas. Não executar `lab-up` ou bootstrap contra as portas de produção.

Em7 de novembro, o primeiro clone retomado era um restauro histórico diferente.
A autenticação QA falhou antes de inferência; esse clone e o seu broker voltaram
a ser parados. O clone v4 correto preservava a fonte e a conta aprovadas. Não
foram criadas contas para adaptar o teste ao clone errado, alteradas ACL de
produção ou modificados documentos originais.

O verificador final valida hash/mtime do original e exatamente uma fonte visível
de83páginas antes de despachar. Retoma o run_id persistido; timeout de cliente
não autoriza nova chave. SQL/auditoria e clientes são passos distintos:

```sh
# Operações QA de validação, não comandos de importação diária:
.venv/bin/python -m scripts.validate_final_real run
.venv/bin/python -m scripts.validate_final_real grounding
```

Requerem credenciais QA válidas entregues pelo emissor oficial PIF e o estado
privado já preparado. Não emitem tokens, registam conexões ou criam outro motor.
A produção lê os quatro diretórios estáveis PIF por papel; perfis QA24h são
separados e devem ser retirados após o ensaio autorizado.

Ver [rotinas diárias](DAILY_USE.md), [relatório](../E2E_VALIDATION_REPORT.md) e
[coordenação PIF](PIF_PRODUCTION_HANDOFF.md).
