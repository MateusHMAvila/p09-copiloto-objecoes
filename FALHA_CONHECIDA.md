# Falha Conhecida — P09 · Copiloto de Objeções com Fonte

> Entrega obrigatória da POC (Green Belt · Praxian AI): registro transparente de um caso real em que a POC ainda falha no Golden Set, com diagnóstico da causa raiz medido em produção e plano concreto de evolução.

---

## 1. Caso Reproduzível (`O17` no Golden Set)

- **ID do caso:** `O17` (`data/golden_set.json`, categoria `ambiguo`)
- **Objeção digitada pelo consultor:**
  > `"Não sei se vou conseguir ir, e se der algum problema antes da viagem?"`
- **Comportamento esperado:** Recuperar `POL-03` (*Política de cancelamento e reembolso — Prazos e percentuais / Remarcação em vez de cancelamento*) e apresentar opções concretas de reembolso escalonado (100% em 7 dias, 80% até 60 dias, 50% de 59 a 30 dias) e remarcação sem multa até 30 dias antes do embarque.
- **Comportamento real observado na POC:**
  - `encontrou_na_base: false` (**falso negativo / abstenção indevida**)
  - `argumentos: []`
  - **Motivo registrado na auditoria:** *"A objeção sobre problemas antes da viagem não é diretamente abordada nos trechos vigentes, que tratam de seguros e procedimentos após a viagem."*

---

## 2. Diagnóstico Técnico (Por que a POC ainda erra)

Analisando os `trechos_recuperados` gravados em `reports/golden_set_report.json` para `O17`, o erro ocorre **na etapa de recuperação (Retrieval)**, não na geração:

| Rank | Documento e Seção Recuperados | Score Híbrido | Semântico | Por que entrou no Top 6 |
|---|---|---|---|---|
| 1 | `POL-06 · O seguro é obrigatório` | `0.568` | `0.492` | Contém `"viagem"` e `"antes do embarque"` |
| 2 | `POL-06 · Emergência no destino` | `0.498` | `0.487` | Alta proximidade semântica com `"problema"` / `"emergência"` |
| 3 | `POL-01 · O que não está incluído em nenhum programa` | `0.489` | `0.428` | Contém `"viagem"` |
| 4 | `POL-06 · Perda de passaporte` | `0.482` | `0.434` | Proximidade semântica com imprevistos de viagem |
| 5 | `POL-02 · Prazo para quitar` | `0.480` | `0.461` | Contém `"antes do embarque"` / `"viagem"` |
| 6 | `POL-04 · Quais programas exigem visto?` | `0.456` | `0.410` | Contém `"viagem"` |

**Causa raiz (Lacuna de Vocabulário / *Vocabulary Mismatch* em objeções implícitas):**
1. O candidato usa linguagem coloquial indireta (*"não sei se vou conseguir ir"*, *"se der algum problema antes da viagem"*) **sem mencionar nenhuma palavra-chave de `POL-03`** (`cancelar`, `desistir`, `reembolso`, `remarcar`, `multa`).
2. Em contraste, o termo `"antes da viagem"` ativa fortemente seções sobre prazos pré-embarque de seguro (`POL-06`), quitação (`POL-02`) e visto (`POL-04`), empurrando `POL-03 · Prazos e percentuais` e `POL-03 · Remarcação em vez de cancelamento` para fora do `top_k=6`.
3. **Comportamento fail-safe preservado:** como `POL-03` não chegou ao contexto do LLM e nossos guardrails proíbem extrapolar fora dos trechos recuperados, o copiloto **preferiu abster de forma segura** (*"não encontrei na base"*) em vez de inventar percentuais de reembolso. É um **falso negativo seguro**, nunca uma alucinação.

*(Limitação secundária correlata observada na auditoria: em perguntas que exijam cálculo aritmético combinado com calendário — ex.: "fechando em 14/12/2026 para saída em 08/03/2027, quantas parcelas cabem até 30 dias antes do embarque?" — o RAG explica a regra de 30 dias da `POL-02`, mas o cálculo exato de parcelas restantes deve ficar numa ferramenta determinística em código, seguindo a Regra 02: "O código decide, o LLM interpreta".)*

---

## 3. Próximo Passo Concreto (Roadmap V2 / Blue Belt)

1. **Query Rewriting / Multi-Query Expansion (com custo controlado):** para objeções genéricas ou curtas, gerar 2–3 formulações de busca orientadas a intenções comerciais da base (*ex.: "cancelamento, desistência, reembolso, remarcação antes do embarque"*) antes da busca híbrida.
2. **Reranking em 2 estágios (Cross-Encoder):** recuperar os Top-15 chunks no primeiro estágio (custo local < 5 ms) e reordenar com um Cross-Encoder leve selecionando os 5 mais relevantes — mantendo `POL-03` no topo mesmo sem sobreposição lexical.
3. **Calculadora determinística de parcelas e reembolso em código:** ferramenta Python usando `DATA_REFERENCIA` (`2026-12-14`) + tabela oficial `POL-01`/`POL-02`/`POL-03` para responder objeções com data específica sem delegar contas ao LLM.
