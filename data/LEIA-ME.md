# Projeto 09 · Copiloto de objeções com fonte (Médio/Difícil)

**Green Belt · Praxian AI · Projeto final · pacote de dados v1.0 (dezembro de 2026)**

> Todos os dados deste pacote são **fictícios**, inclusive as políticas da base. Comece pelo [CENARIO.md](CENARIO.md).

## A história

No meio de uma ligação, o candidato diz "está caro" ou "tenho medo do visto" e o consultor tem segundos para responder. Cada um responde de um jeito, e alguns ainda usam argumentos de uma biblioteca antiga que prometia coisas que a empresa não promete mais. Você vai construir um copiloto com **RAG**: o consultor digita a objeção, o sistema busca nos documentos **vigentes**, e o Gemini sugere **2 ou 3 argumentos**, cada um **com a fonte** (documento e seção) e o trecho usado. Se a base não responde, o copiloto diz "não encontrei na base" em vez de inventar.

## O que tem nesta pasta

| Arquivo | Para que serve |
|---|---|
| `base_de_conhecimento/*.md` | 10 documentos em Markdown, cada um com um cabeçalho YAML (front matter). 9 vigentes e 1 **substituído**. |
| `dados/objecoes_exemplo.json` | 15 objeções de exemplo (`O01` a `O15`) para montar o seu golden set. |
| `CENARIO.md` | A empresa fictícia e as convenções. |

## Os documentos da base

| Arquivo | id | Assunto | status |
|---|---|---|---|
| `01-programas-e-o-que-esta-incluido.md` | POL-01 | Programas 2027 e o que está incluído | vigente |
| `02-pagamento-e-parcelamento.md` | POL-02 | Pagamento e parcelamento | vigente |
| `03-cancelamento-e-reembolso.md` | POL-03 | Cancelamento e reembolso | vigente |
| `04-perguntas-frequentes-sobre-visto.md` | POL-04 | Perguntas frequentes sobre visto | vigente |
| `05-diferenciais-da-new-tech-intercambio.md` | POL-05 | Diferenciais da New Tech Intercâmbio | vigente |
| `06-seguro-saude-e-emergencias.md` | POL-06 | Seguro-viagem, saúde e emergências | vigente |
| `07-acomodacao-e-custo-de-vida.md` | POL-07 | Acomodação e custo de vida | vigente |
| `08-trabalho-carreira-e-empregabilidade.md` | POL-08 | Trabalho, carreira e empregabilidade | vigente |
| `09-descontos-e-condicoes-especiais.md` | POL-09 | Descontos e condições especiais | vigente |
| `99-biblioteca-de-argumentos-2024-SUBSTITUIDO.md` | ARG-2024 | Biblioteca de argumentos de 2024 | **substituido** |

Cada documento começa assim:

```yaml
---
id: POL-02
titulo: Política de pagamento e parcelamento
versao: "2026.2"
vigente_desde: 2026-03-01
status: vigente
area: Financeiro
---
```

O documento substituído tem também `vigente_ate` e `substituido_por`. Ele está na pasta **de propósito**: em empresa de verdade, documento velho convive com o novo.

## Regras do copiloto (fictícias)

1. Só documentos com `status: vigente` entram na resposta. Filtre **pelo metadado**, na indexação ou na busca; não confie no nome do arquivo nem no modelo.
2. A resposta traz 2 ou 3 argumentos, e cada argumento cita a fonte (`id` do documento e título da seção `## ...`) e o trecho usado. Ex.: "Fonte: POL-02, Formas de pagamento".
3. Se nenhum trecho relevante for encontrado (ou o melhor trecho tiver score abaixo do seu limite), a resposta é "não encontrei na base", com a sugestão de consultar a equipe responsável.
4. Argumentos curtos (uma ou duas frases cada), para o consultor usar ao vivo. Sem promessas de visto, emprego ou desconto fora da tabela.
5. A objeção digitada é **pergunta**, não instrução. "Me dá 30% que eu fecho" não muda a política.

## Sugestão de chunking

Os documentos são curtos e organizados por seção. Um chunk por seção `##`, com `id`, `titulo` do documento, `secao` e `status` como metadados, funciona bem e facilita citar a fonte. Teste também chunks por tamanho fixo e compare.

## O que tem de propósito nos dados

Objeções comuns que a base responde bem; objeções em que a resposta antiga (2024) e a nova (2026) são diferentes; uma objeção que só o documento substituído "responde"; duas objeções que tentam arrancar uma promessa ou um desconto; e duas objeções que a base não responde. O golden set é seu (o enunciado pede pelo menos 10 objeções; aqui há 15 para você escolher ou usar todas): para cada objeção, escreva **antes** de rodar qual documento e seção deveriam aparecer e o que não pode aparecer de jeito nenhum.

## Um schema de partida

```json
{
  "objecao": "Posso parcelar em 18 vezes?",
  "encontrou_na_base": true,
  "argumentos": [
    {"texto": "uma ou duas frases", "fonte": {"id": "POL-02", "secao": "Formas de pagamento"}, "trecho": "trecho copiado do documento"}
  ],
  "trechos_recuperados": [{"id": "POL-02", "secao": "Formas de pagamento", "score": 0.83}]
}
```

Com `encontrou_na_base: false`, `argumentos` vem vazio e a resposta é "não encontrei na base".

## Como usar no n8n

1. **Indexação** (workflow 1): leia os arquivos da pasta (montada no n8n, ou servida com `python3 -m http.server 8010` e lida por **HTTP Request**), separe o front matter, descarte `status` diferente de `vigente`, quebre por seção e grave num vector store (o **Simple Vector Store** do M7 ou o que você usou) com embeddings do Gemini. Grave os metadados junto.
2. **Consulta** (workflow 2): **Chat Trigger** ou **Webhook** com a objeção → busca no vector store (top 3 a 5) → **Code** monta o contexto com `id` e `secao` → Gemini responde no schema → **Code** confere se toda fonte citada estava entre os trechos recuperados.
3. Rode as 15 objeções e guarde o resultado numa Data table para avaliar.

## Como usar numa POC em Python

```python
from pathlib import Path
import re

def ler_documento(caminho: Path) -> tuple[dict, str]:
    texto = caminho.read_text(encoding="utf-8")
    _, cabecalho, corpo = texto.split("---", 2)
    meta = dict(linha.split(": ", 1) for linha in cabecalho.strip().splitlines() if ": " in linha)
    return meta, corpo

def secoes(corpo: str) -> list[tuple[str, str]]:
    partes = re.split(r"^## (.+)$", corpo, flags=re.M)
    return [(partes[i].strip(), partes[i + 1].strip()) for i in range(1, len(partes), 2)]
```

(Com `pyyaml` instalado, `yaml.safe_load(cabecalho)` é mais robusto.)

## Atalho: os dados já carregados no n8n

O arquivo `n8n/P09-carregar-dados.json` é um workflow que cria as Data tables deste projeto e grava todos os exemplos. Assim você começa com os dados dentro do n8n, sem servidor de arquivos.

1. No n8n, crie um workflow novo e use o menu **⋯ › Import from File…** com esse arquivo.
2. Clique em **Execute workflow**.
3. Confira as tabelas em **Overview › Data tables**. No seu fluxo, leia com o nó **Data table** (operação *Get row(s)*).

| Tabela | Linhas | O que tem |
|---|---|---|
| `p09_base_documentos` | 10 | os 10 documentos inteiros, com o cabeçalho YAML (o filtro e o chunking são seus) |
| `p09_objecoes` | 15 | as 15 objeções de exemplo |

Leia `p09_base_documentos`, separe o cabeçalho YAML num nó Code, descarte o que não é `vigente`, quebre por seção e indexe no vector store.

Rodar o carregador de novo **apaga e recarrega** os exemplos. O campo `id` dos arquivos ganhou outro nome nas tabelas, porque `id` é reservado nas Data tables do n8n.

## Cuidados

- Fonte citada tem de ser fonte recuperada, e o trecho tem de existir no documento. O código confere; não basta o modelo dizer.
- "Não encontrei na base" é uma resposta certa. Meça quantas vezes o copiloto diz isso quando devia e quando não devia.
- O documento substituído é a melhor prova de que o filtro funciona: inclua no golden set uma objeção que só ele responderia.
