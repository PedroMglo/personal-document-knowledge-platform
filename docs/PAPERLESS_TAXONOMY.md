# Taxonomia e política Paperless

O guia de utilização com exemplos e todas as tags observadas está em
[PAPERLESS_GUIDE.md](PAPERLESS_GUIDE.md). Esta página é a referência de integração.

1. O Paperless é o arquivo único. Tipos, correspondentes, tags e campos descrevem
   documentos; owner e permissões de objeto controlam o acesso.
2. O workflow `PDKP - Review incoming` prepara revisão de documentos adicionados.
   `Rever/Indexacao` é veto enquanto a revisão não terminar.
3. A rota técnica da casa exige owner autorizado, `KB/Casa`, `Indexacao/Aprovada`
   e ausência dos vetos. O leitor também precisa de autorização live na fonte.
4. `Sensivel/Restrito` impede rotas técnicas gerais. Uma rota restrita exige opt-in,
   aprovação distinta, domínio e identidades próprios; não se retira a sensibilidade
   para contornar a regra.
5. Tags com `PIF050`, `Sintetico` e `PrivateValidation` pertencem aos ensaios.
   Não são instruções de classificação geral nem concessões de acesso.
6. Reconciler e consultas verificam a API Paperless atual. Um webhook apenas
   sinaliza alterações; não comprova autorização, revisão ou entrega PIF.
7. Um campo `Divisao` é uma pista a reconciliar com UUID canónico. Não cria schemas,
   relações ou equipamentos. Criar um domínio é uma operação administrativa separada.
8. Aprovar indexação não confirma entidades/factos. A revisão humana é outra
   operação, com evidência e versão próprias.

Os nomes das tags de controlo são contratos exatos. Não renomear por razões
cosméticas sem rever registry, políticas e testes. Não ativar correspondência
automática para aprovar documentos indiscriminadamente.

[Domínios](DOMAINS.md) · [Integração PIF](PIF_INTEGRATION.md) ·
[Contrato de origem](../contracts/knowledge-source-v1.schema.json)
