# Avaliação e seleção local

Seleção funcional neste hardware: **Qwen3 8B Q4_K_M** para extração/RAG e
**Qwen3 Embedding0.6B1024** para vetores. Ambos já estavam instalados. Não se
descarregaram pesos novos na bateria inicial nem se alteraram configurações de outros projetos.
Esta decisão vale para os testes medidos; não certifica o melhor modelo universal.

RTX4060Laptop8GiB, RAM30GiB, RyzenAI9HX37024threads. Runtime Ollama0.24.0,
temporário sem rede externa, pesos read-only, CUDA obrigatória e verificada.
Qwen8B ocupou6559502464bytes VRAM; embedding1836315456bytes. Carga serial evita
manter ambos simultaneamente na VRAM. Contexto de QA limitado, não a capacidade
máxima anunciada pelo fabricante. Não foram interrompidos workloads alheios.

## Comparação executada

Três casos técnicos portugueses sintéticos, mesmo schema e evidência:

| Extração | JSON válido | Evidência válida | Factos esperados |
|---|---:|---:|---:|
| Qwen3.5 4B Q4_K_M instalado | 0/3 | 0/3 | 0/4 |
| Qwen3 8B Q4_K_M instalado | 3/3 | 3/3 | 4/4 |
| Gemma3 4B instalado | 3/3 | 2/3 | 4/4 |

O teste inicial com instruções insuficientes foi preservado, não descartado.
Qwen8B:16,25/2,90/5,56s por caso, incluindo carga inicial. O corpus é pequeno;
não permite estimar precisão/recall numa ficha inteira.

| Embedding / 8 perguntas iguais | Top1 | MRR | Lote com carga |
|---|---:|---:|---:|
| Potion multilingual256CPU | 6/8 | 0,8750 | 3,70s |
| BGE-M3 1024GPU | 7/8 | 0,9167 | 36,47s |
| Qwen3 Embedding0.6B1024GPU | 7/8 | 0,9375 | 11,26s |

Percurso documental real atual Qwen8B/PIF0.4:16 chamadas/16JSONválidos,17784tokens
entrada,13542saída,337,65s extração,51propostas aceites,144chunks/vetores. O ensaio
histórico0.3 teve8chamadas/24propostas/85vetores e permanece preservado. Validação garante
evidência literal/valores, mas revisão semântica completa e cobertura continuam
pendentes. A seleção focou oito páginas; não equivale a interpretar visualmente83.
REST real:8/8respostas200 depois da correção de citações;7documentadas e1unknown.
Isto mede operacionalidade/proveniência, não oito respostas semanticamente certificadas.

Visão, mesma imagem/tabela portuguesa sintética e mesmo schema: no reteste com
think=false, Gemma3GPU4,35GB/13,64s/JSONválido/0de3campos; Qwen3.5GPU5,92GB/
26,64s/JSONválido/3de3campos. O teste inicial Gemma levou7,43s e também falhou.
Qwen3.5 é candidato local para visão, **não validado em PDFs privados** nem
integrado como input visual mediado pela PIF. Uma tabela simples não certifica
plantas, desenhos ou tabelas complexas. A falha JSON no benchmark textual anterior
não é a mesma capacidade que este teste visual. Nenhum novo peso foi necessário.
Reranker não foi instalado: não há ganho medido que justifique outro modelo.

## Alternativas verificadas em fontes oficiais

Qwen3-8B é Apache2 e permite modos com/sem raciocínio. Mantém-se a quantização
instalada que passou schema/evidência; variantes maiores aumentam pressão nos
8GiB sem vantagem demonstrada no corpus. [Ficha oficial](https://huggingface.co/Qwen/Qwen3-8B).

Qwen3-Embedding0.6B é Apache2, multilingue100+, contexto32k e até1024dimensões.
A dimensão e os prefixos usados ficam fixados no perfil; o tempo/memória acima
são medições locais, não promessas da ficha. [Ficha oficial](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B).

Qwen3.5-4B é Apache2 e multimodal. A versão quantizada já existe e passou a tabela
sintética de visão; deve passar avaliação documental e integração mediada antes
de assumir extração visual de produção. Não substitui Qwen8B na extração textual
onde falhou o schema. Não há motivo para descarregar outra cópia.
[Ficha oficial](https://huggingface.co/Qwen/Qwen3.5-4B).

EmbeddingGemma oferece alternativa menor: pacote Ollama622MB, contexto2K e
100+línguas; requer Ollama>=0.11.10. Não foi instalado nem comparado. Menor tamanho
não demonstra melhor recuperação deste corpus; licença/termos devem ser revistos
na origem antes de adoção. [Distribuição oficial Ollama](https://ollama.com/library/embeddinggemma).

Decisão de configuração: manter os dois Qwen já medidos. Os candidatos seguintes
foram autorizados depois da bateria inicial; o download não demonstra vantagem
nem autoriza substituição automática do perfil, índice ou modelo de produção.

## Candidatos descarregados e comparados

Os dois downloads pedidos pelo proprietário terminaram no store do projeto.
Não se alterou o daemon global, nem se eliminaram pesos existentes. O container
pdkp-model-download ficou parado após a conclusão. Os13blobs únicos totalizam
7924373473bytes, com SHA256/tamanho verificados. Não há documentos privados no
ambiente de transferência; downloads não são chamadas de inferência.

| Modelo fixado | Bytes | Digest no runtime |
|---|---:|---|
| qwen3-vl:4b-instruct-q4_K_M | 3337225651 | 84f7ed8042fa7cdbd902f7dcb7d0370e032095047cc3244179f263b77b5bc318 |
| gemma4:e2b-it-q4_K_M | 4587156505 | b37049369adfe3d2b653af0ab301a062ca5cbe96ace6aa0d3f2559ee9b563fc2 |

Identidade, capacidades e licença foram consultadas nos metadados locais e fontes
oficiais; ambos fornecem completion/vision. Contextos anunciados: Qwen262144,
Gemma131072; não são contextos certificados para8GiB. Os testes limitam contexto,
executam um modelo de cada vez e verificam CUDA/digest antes/depois.
[Qwen3-VL oficial](https://ollama.com/library/qwen3-vl:4b-instruct-q4_K_M),
[Gemma4 oficial](https://ollama.com/library/gemma4:e2b-it-q4_K_M).

Runtime0.40.13 fixado no projeto, container network=none sem portas, root read-only,
blobs read-only, capabilities removidas, OLLAMA_NO_CLOUD=true. Atestação: apenas lo,
zero rotas, ligação externa errno101. Relay separado permite só os dois pins, sem
pull ou gestão de modelos. Artefactos privados em candidate-benchmark/ e
candidate-transport/. O runtime global0.24.0 permaneceu intacto.

Mesmo corpus textual português/schema/evidência: ambos3/3JSON,3/3evidência e
4/4factos esperados. Qwen3-VL40,71/1,43/2,80s; Gemma4136,61/0,74/1,48s.
Primeiro caso inclui carga fria. Mesma tabela sintética: Qwen3-VL3/3campos,
14,11s; Gemma4 2/3campos,24,04s, referência de pavimento errada. Em Qwen3-VL,
API reportou3571890257bytes VRAM. Gemma reportou apenas0,33–0,47GiB via API,
mas nvidia-smi observou3092–3194MiB com esse modelo e nenhum outro residente;
o valor da API não representa toda a memória CUDA. Não dimensionar produção
pelos0,47GiB. Workloads alheios não foram interrompidos.

## Mesmo documento real através da PIF

Cada candidato foi executado pela PIF0.4.1 com os mesmos processors home_ai1.0.2,
mesmas oito páginas/dezasseis janelas e os144chunks/páginas/hashes idênticos ao
baseline Qwen8B. Bases/roles independentes no servidor55439 existente. O modelo
não escolhe destinos; nove contratos/recibos tipados, dimensão1024 e before/after
SQL verificados. Repetição da submissão não criou novas linhas ou inferências.

| Resultado | Qwen3 8B baseline | Gemma4 E2B | Qwen3-VL4B |
|---|---:|---:|---:|
| Chamadas/JSON válidos | 16/16 | 16/16 | 16/16 |
| Tokens entrada/saída | 17784/13542 | 16288/6565 | 17656/7480 |
| Geração | 337,65s | 58,51s | 147,50s |
| Propostas aceites/rejeitadas | 51/39 | 39/23 | 35/19 |
| Divisões | 2 | 0 | 1 |
| Materiais | 5 | 12 | 7 |
| Equipamentos | 4 | 2 | 3 |
| Energia | 6 | 5 | 5 |
| Manutenção | 22 | 18 | 12 |
| Relações | 4 | 0 | 6 |
| Pendentes | 8 | 2 | 1 |
| Chunks/vetores | 144/144 | 144/144 | 144/144 |
| Tempo E2E | 362,15s | 141,28s | 174,56s |

Embeddings são Qwen0.6B em todos. Latências de carga/cache e runtimes diferem;
estes tempos são medições do percurso, não benchmark controlado de throughput.
Contagens de propostas, evidência literal e JSON não são precisão/recall nem
confirmação física. Ground truth semântico/revisão humana completa permanecem
pendentes. Nenhum candidato foi promovido automaticamente.

REST real: baseline8/8HTTP200 (7documentadas/1unknown), Gemma8/8 (6/2),
Qwen3-VL7/8 (4/3 e uma503). Gemma não fundamentou a pergunta energética e a
financeira. Qwen3-VL declarou documented com zero citações na pergunta financeira;
o servidor recusou corretamente com503, sem fallback. MCP9tools/4consultas e
recusas de fonte/domínio passaram nos candidatos. Não declarar a bateria completa
Qwen3-VL aprovada apenas porque as chamadas MCP funcionaram.

## Visão real e decisão de configuração

Página técnica densa física65 do mesmo PDF, checksum/ACL verificados antes/depois,
renderizada apenas no anfitrião em container sem rede. Duas tentativas Qwen3-VL
com a mesma imagem2000px: prompt conciso e schema explícito. GPU e JSON válidos,
mas **zero entidades em ambas**,8,51s/8,73s. Nenhum pixel ou conteúdo privado saiu
do processamento local. É avaliação VLM direta, sem escrita SQL e sem alegar
integração visual na PIF; o provider/SDK0.4.1 ainda só medeia texto.
Não comprova extração de plantas/tabelas complexas nem leitura visual das83páginas.

Manter **Qwen3 8B Q4_K_M + Qwen3 Embedding0.6B1024** no perfil validado. Gemma4
é alternativa textual mais rápida nesta seleção, mas não demonstrou cobertura
superior; Qwen3-VL passou a tabela sintética mas falhou a página real e uma resposta
RAG. A decisão apoia-se em execução e limites observados, não em número de parâmetros
ou novidade do modelo. Não há evidência que justifique outro download/reindexação
nesta fase. Reranker continua sem necessidade medida.

Evidências privadas reproduzíveis: scripts/verify_ollama_downloads.py,
scripts/e2e_candidate_benchmark.py, scripts/e2e_model_document.py,
scripts/e2e_model_clients.py e scripts/e2e_real_visual_probe.py. Ver o relatório E2E
para runs, contagens SQL, falhas e estado de produção. Modelos novos permanecem
no store do projeto, sem alterar configurações de outros projetos.

## Extensão Office/EML no mesmo hardware — 2026-11-03

Mesmo conjunto sintético DOCX/XLSX/PPTX/ODT/EML, conector real e PIF0.5.0:

| Modelo / processor | Chamadas / JSON | Formatos com factos aceites | Chunks / vetores1024 |
|---|---:|---:|---:|
| Qwen3 8B / 1.1.0 | 5/5 | 3/5 | 5/5 |
| Qwen3.5 4B / 1.1.0 | 5/5 | 3/5 | 5/5 |
| Qwen3 8B / candidato1.1.1 | 5/5 | 4/5 | 5/5 |
| Qwen3 8B / 1.1.1, inferência nova | 5/5 | 4/5 | 5/5 |

As instruções1.1.1 pedem evidência literal antes do facto e não obrigam a preencher
seis entidades. Schema e validação mantêm-se. Os wheels foram publicados apenas
no registry QA pelas interfaces oficiais, preservando1.1.0. O PPTX não produziu
factos aceites no candidato, mas o conteúdo indexado sustentou respostas com
fontes pela API e MCP. A melhoria de cobertura não é uma medição de precisão,
nem prova equivalência das entidades entre inferências. O baseline não foi
substituído em produção.

Os cinco casos positivos REST e uma resposta MCP usaram GPU local; o negativo
de número de série sem evidência passou após um guard determinístico, sem nova
geração. Este negativo não é apresentado como sucesso do LLM. Não há vantagem
medida que justifique outro download ou mudança automática de modelo.
Novos ensaios de processamento dependem da revisão do sandbox corrigido da PIF;
as provas acima são anteriores ao advisory recebido na coordenação007.
