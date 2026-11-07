"""No credentials, network calls or mutations: the repository's entry points."""

print("""Personal Document & Knowledge Platform

Dia a dia:
  make profiles    Listar perfis locais e distinguir QA de utilização normal
  make links       Endereços Paperless / Knowledge / MCP do perfil selecionado
  make status      Verificar autenticação API, sem inferência
  make portal-token   Mostrar o token no teu terminal para ligar ao portal; nunca enviar pelo chat
  make production-status   Estado local de serviços, modelos, NVIDIA e backups; sem inferência
  PDKP_PROFILE=review make status   Selecionar outro perfil explícito

Primeira preparação do cliente local:
  .venv/bin/python -m knowledge.operator init

Documentação e desenvolvimento:
  make diagrams    Gerar SVG/PNG a partir do diagrama versionável
  make docs-check  Verificar links e organização da documentação
  make test        Testes unitários
  make lint        Verificação estática
  make setup       Preparar dependências locais pelo lockfile
  make qa-pif-env  Suplemento do venv para os ensaios com a CLI PIF congelada

README.md explica o fluxo diário. docs/PAPERLESS_GUIDE.md explica as etiquetas.
Comandos lab-* são ferramentas de ensaio; não são o arranque da instalação pessoal.
""")
