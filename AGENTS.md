# AGENTS.md · Copiloto de Objeções com Fonte (P09)

Instruções para assistentes de IA que trabalham neste repositório. Leia antes de mudar qualquer coisa.

## O que é

POC final do curso Praxian AI (Green Belt), projeto 09. É um copiloto interno para o atendente da New Tech Intercâmbio (empresa fictícia): recebe a objeção do candidato e devolve 2 ou 3 argumentos, cada um com a fonte e o trecho literal de uma das 9 políticas vigentes de 2026. Sem evidência, responde "não encontrei na base". Nunca promete desconto fora da tabela, visto aprovado ou emprego.

Stack: Python 3.12, FastAPI, Pydantic v2, busca híbrida (embeddings + BM25), Gemini (padrão do curso) ou OpenAI.

## Se existir a pasta `_entrega/`

Ela traz as tarefas de entrega do dono: medir com Gemini, publicar no GitHub e abrir o PR. Leia `_entrega/PUBLICAR_NO_GITHUB.md` e siga o roteiro. **O dono não é da área de tecnologia:** explique cada passo em português simples e peça a ele só o que exige a pessoa. A pasta está no `.gitignore` e não vai para o repositório.

## Comandos

No Windows, os programas ficam em `.\.venv\Scripts\`; no Linux e no macOS, em `.venv/bin/`.

| Para quê | Comando |
|---|---|
| Criar o ambiente | `py -3.12 -m venv .venv` e depois `pip install -r requirements.txt` |
| Testes (56) | `python -m pytest` |
| Lint | `ruff check .` |
| Indexar a base | `copiloto index` |
| Avaliar o golden set (20 casos) | `copiloto eval` |
| Avaliar os casos inéditos (12) | `copiloto eval --set inedito` |
| Consultar pelo terminal | `copiloto ask "Posso parcelar em 18 vezes?"` |
| Abrir a interface | `copiloto serve` e depois http://127.0.0.1:8000 (slides em `/slides`) |

As chaves ficam no `.env`, criado a partir do `.env.example`. Com `LLM_PROVIDER=auto`, o sistema usa o Gemini se `GEMINI_API_KEY` estiver preenchida.

## Regras que não podem ser quebradas

1. **Segredos:** chave só no `.env`, que é ignorado pelo git. Nunca leia, imprima ou commite o valor. `tests/test_no_secrets.py` precisa passar. Chave em commit elimina o projeto do curso.
2. **Dados:** `data/` é fictício e idêntico ao pacote do instrutor. Não troque por dados reais e não edite as políticas.
3. **Avaliação honesta:** não ajuste prompt, limiares ou código aos casos de `data/holdout_set.json`, e não edite gabaritos para subir a nota. O caso `O17` é a falha conhecida documentada.
4. **O código decide, o LLM interpreta:** o filtro `status == vigente`, a verificação literal das citações, o guardrail de promessas e a calculadora são código determinístico. Não mova essas decisões para o LLM.
5. **Schema sempre:** toda saída do modelo passa pelo schema Pydantic (`src/copiloto/domain/models.py`) antes de seguir.
6. **Teste junto:** toda mudança de comportamento vem com teste em `tests/`. Rode pytest e ruff antes de commitar.
7. **Números com origem:** os números do README, dos slides e dos roteiros vêm dos relatórios em `reports/`. Se rodar `copiloto eval` de novo, atualize os documentos com os números reais, mesmo que piorem.

## Mapa do código

| Caminho | Papel |
|---|---|
| `src/copiloto/ingestion/` | Lê o YAML de cada política, descarta o que não é vigente e divide por seção `##`. |
| `src/copiloto/retrieval/` | Busca híbrida (embeddings + BM25 + fusão). |
| `src/copiloto/pipeline/` | Orquestração com nova tentativa guiada (`copilot_service.py`) e prompts. |
| `src/copiloto/guardrails/` | Guarda de entrada, verificador de citação literal e guardrail de promessas. |
| `src/copiloto/domain/` | Schemas (`models.py`) e regras comerciais: calculadora e painel de governança. |
| `src/copiloto/evaluation/` | Avaliação do golden set e dos inéditos (`golden_runner.py`) e benchmark de chunking. |
| `src/copiloto/providers/` | Adaptadores do Gemini e da OpenAI. |
| `src/copiloto/api/app.py` | API FastAPI que também serve a interface (`web/`). |
| `data/` | Políticas, golden set, casos inéditos e exemplos do instrutor. |
| `reports/` | Relatórios gerados pelas avaliações. |
| `docs/` | Roteiros da demo (8 min) e do vídeo (2 min), slides e benchmark. |
| `n8n/` | Workflows bônus. |

Documentos de entrega: `README.md`, `PLANO_DO_PROJETO.md` e `FALHA_CONHECIDA.md`.
