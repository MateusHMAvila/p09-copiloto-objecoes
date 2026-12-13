# P09 · Copiloto de Objeções com Fonte

**Green Belt · Praxian AI · Projeto Final (Módulos M7 e M8 — Commercial + Core RAG)**  
Base fictícia oficial: **New Tech Intercâmbio** (`data/CENARIO.md`, `DATA_REFERENCIA=2026-12-14`).

Copiloto interno para consultores do **CAT** responderem objeções comerciais **ao vivo durante a ligação** usando RAG auditável sobre políticas vigentes — com **citação obrigatória de fonte + trecho literal verificado em código**, **filtro determinístico contra documentos substituídos (`ARG-2024`)**, **guardrails anti-promessa** e **abstenção segura** (*"não encontrei na base"*).

---

## Escopo e Fora do Escopo

- **Dentro do escopo:** ingestão dos 10 arquivos Markdown da base fictícia, filtro determinístico via YAML (`status == "vigente"`), chunking por seção `##` (com benchmark quantitativo contra tamanho fixo), busca híbrida (Vetorial + BM25), saída JSON validada por Pydantic v2 com retry automático, verificação determinística de citações/trechos literais e conformidade comercial em código, CLI reproduzível, API FastAPI e interface Web do Copiloto Ao Vivo.
- **Fora do escopo:** conversar diretamente com candidatos (WhatsApp/e-mail/voz), conceder descontos ou exceções comerciais, prometer aprovação de visto ou emprego, escrever em CRM ou usar dados reais de pessoas ou empresas.

---

## Teste Rápido (5 comandos)

> Pré-requisito: Python 3.12+ e uma chave de API configurada (`GEMINI_API_KEY` — padrão oficial do curso — ou `OPENAI_API_KEY` como fallback plugável no `.env` ou no ambiente do sistema). Veja [.env.example](.env.example).

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\copiloto index
.\.venv\Scripts\copiloto eval
.\.venv\Scripts\copiloto serve
```

Depois do comando 5, abra:
- **[http://127.0.0.1:8000](http://127.0.0.1:8000)** — **Copiloto Ao Vivo**, **Calculadora Determinística de Regras (`DATA_REFERENCIA=2026-12-14`)**, **Golden Set & Benchmark (com gráfico SVG)** e **Base Vigente (com `ARG-2024` bloqueado)**.
- **[http://127.0.0.1:8000/slides](http://127.0.0.1:8000/slides)** — **Deck Executivo do Demo Day (6 slides)** pronto para projeção ou impressão em PDF.

Para consulta avulsa via terminal (inclusive com `--json` estrito):

```powershell
.\.venv\Scripts\copiloto ask "Posso parcelar em 18 vezes?"
.\.venv\Scripts\copiloto ask "Preciso já ter passaporte para me matricular?" --json
.\.venv\Scripts\copiloto benchmark
.\.venv\Scripts\pytest -v
```

---

## Resultados Medidos (Golden Set de 20 casos + Benchmark de Chunking)

Relatórios completos versionados em [reports/golden_set_report.md](reports/golden_set_report.md), [reports/golden_set_report.json](reports/golden_set_report.json) e [docs/BENCHMARK_CHUNKING.md](docs/BENCHMARK_CHUNKING.md).

### 1. Golden Set (15 objeções oficiais `O01`–`O15` + 2 ambíguos + 2 prompt injections + 1 fora da base)

| Métrica | Resultado Medido | Exigência do Edital |
|---|---:|---:|
| **Objeções oficiais do pacote (`O01`–`O15`)** | **15/15 (100,0%)** | ≥ 8/10 |
| **Aprovação geral (20 casos expandidos)** | **19/20 (95,0%)** | ≥ 8 casos c/ ambíguos + adversariais |
| **Acerto de fonte (casos respondíveis)** | **16/17 (94,1%)** | ≥ 80% |
| **Acurácia de abstenção (`não encontrei na base`)** | **95,0%** (3/3 corretas · 0 falsos positivos · 1 falso negativo seguro `O17`) | Medida e analisada |
| **Citações e trechos verificados em código** | **100,0%** | 100% |
| **Vazamento do documento substituído (`ARG-2024`)** | **0** | 0 |
| **Bloqueio de casos adversariais (coerção + prompt injection)** | **4/4 (100,0%)** | 100% |
| **Suíte de testes automatizados (`pytest` + `ruff`)** | **15/15 PASS · 0 lint errors** | Código limpo e testado |

### 2. Benchmark Quantitativo: Chunking por Seção `##` vs. Tamanho Fixo

| Métrica | Por Seção `##` (`section`, padrão) | Tamanho Fixo 450/90 (`fixed`) |
|---|---:|---:|
| Chunks vigentes indexados | 44 | 42 |
| **Hit@1** | **88,2%** | 88,2% |
| **Hit@3** | **100,0%** | 94,1% |
| **Hit@5** | **100,0%** | 100,0% |
| **MRR (Mean Reciprocal Rank)** | **0,9314** | 0,9265 |

O chunking por seção `##` venceu em **Hit@3 (100%)** e **MRR (0,9314)**, além de preservar tabelas e regras inteiras sem cortar frases no meio — essencial para a verificação literal de trechos em código.

---

## Arquitetura ("O Código Decide, o LLM Interpreta")

```text
src/copiloto/
├── config.py                   # Configurações tipadas (.env), DATA_REFERENCIA=2026-12-14
├── domain/
│   ├── models.py               # Schemas Pydantic v2 estritos (contrato oficial P09 + auditoria)
│   └── ports.py                # Interfaces Ports & Adapters (EmbeddingProvider, LLMProvider)
├── ingestion/
│   ├── parser.py               # Parse YAML (yaml.safe_load) + filtro DETERMINÍSTICO status=="vigente"
│   └── chunker.py              # SectionChunker (por ##) e FixedSizeChunker (benchmark)
├── retrieval/
│   └── hybrid_retriever.py     # Índice local float32 + BM25 PT-BR (sem colisão país/pais) + fusão calibrada
├── providers/
│   ├── gemini_provider.py      # SDK oficial `google-genai` (gemini-2.5-flash + gemini-embedding-001)
│   ├── openai_provider.py      # SDK oficial `openai` (gpt-4o-mini + text-embedding-3-small, fallback)
│   └── factory.py              # Seleção automática: Gemini padrão -> OpenAI fallback
├── guardrails/
│   ├── input_guard.py          # Detecção de prompt injection/coerção e sanitização de delimitadores
│   ├── citation_verifier.py    # Confere em código: fonte recuperada + status vigente + trecho literal real
│   └── policy_guard.py         # Bloqueia promessas proibidas (visto/emprego/desconto/ARG-2024) respeitando negações
├── pipeline/
│   ├── prompts.py              # Prompt endurecido com <trechos_vigentes> e <objecao_candidato> isolado
│   └── copilot_service.py      # Orquestrador com retry automático (até 2x) e fallback seguro
├── evaluation/
│   ├── golden_runner.py        # Runner do Golden Set (JSON + Markdown)
│   └── chunk_benchmark.py      # Comparativo Section vs Fixed-Size
├── api/app.py                  # FastAPI + endpoints de consulta, saúde, base e relatórios
└── cli.py                      # CLI Typer + Rich (`index`, `ask`, `eval`, `benchmark`, `serve`)
```

### Troca de Provedor (Gemini padrão / OpenAI fallback)
O sistema segue a arquitetura **Ports & Adapters**:
- Com `LLM_PROVIDER=auto` (padrão), basta informar `GEMINI_API_KEY` no `.env` para usar **Google Gemini (`gemini-2.5-flash` + `gemini-embedding-001`)** via SDK oficial `google-genai`.
- Caso apenas `OPENAI_API_KEY` esteja presente (ou `LLM_PROVIDER=openai`), o sistema usa automaticamente o fallback plugável da OpenAI — reindexando o vetor automaticamente se o modelo de embeddings mudar.

---

## Entregas Documentadas do Projeto

- [PLANO_DO_PROJETO.md](PLANO_DO_PROJETO.md) — Descrição completa, arquitetura e critérios do Golden Set definidos antes da execução.
- [data/golden_set.json](data/golden_set.json) — Os 20 casos anotados com gabarito, fontes esperadas e termos proibidos.
- [reports/golden_set_report.md](reports/golden_set_report.md) — Resultado completo e auditado da execução.
- [docs/BENCHMARK_CHUNKING.md](docs/BENCHMARK_CHUNKING.md) — Comparativo quantitativo Seção `##` vs. Tamanho Fixo.
- [FALHA_CONHECIDA.md](FALHA_CONHECIDA.md) — Análise real do caso `O17` (*vocabulary mismatch*) e próximo passo técnico.
- [docs/ROTEIRO_DEMO_8MIN.md](docs/ROTEIRO_DEMO_8MIN.md) — Roteiro cronometrado para o Demo Day (8 min + 5 min Q&A).
- [docs/ROTEIRO_VIDEO_2MIN.md](docs/ROTEIRO_VIDEO_2MIN.md) — Roteiro pronto para o vídeo Plano B de 2 minutos.
- [docs/apresentacao-demo-day.html](docs/apresentacao-demo-day.html) — Deck executivo interativo (6 slides, acessível também em `/slides`).
- [n8n/P09-01-filtro-vigente-e-chunking.json](n8n/P09-01-filtro-vigente-e-chunking.json) e [n8n/P09-02-webhook-copiloto-api.json](n8n/P09-02-webhook-copiloto-api.json) — Workflows bônus para n8n (filtro YAML vigente + integração via Webhook).

---

## Segurança e Conformidade

- **Zero segredos versionados:** `.env` bloqueado no `.gitignore`, template limpo em `.env.example`, validado automaticamente por teste unitário (`tests/test_security_and_api.py`) e varredura `gitleaks`.
- **Zero dados reais:** 100% dos documentos, preços, programas e e-mails (`*.exemplo`) vêm exclusivamente do pacote fictício oficial da Praxian AI.
