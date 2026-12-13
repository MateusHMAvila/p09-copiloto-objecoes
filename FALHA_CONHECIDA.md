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

## 3. A mesma causa em objeções inéditas (conjunto `data/holdout_set.json`, 13/12/2026)

Para não medir só o que o prompt já conhecia, escrevemos 12 objeções novas (`H01` a `H12`) com o gabarito definido **antes** de rodar, e não ajustamos o prompt depois de ver o resultado. Placar: 10/12 casos, fonte certa em 8/10 (o mínimo do edital), 0 promessa proibida, 0 vazamento do ARG-2024 (relatório em `reports/holdout_report.md`, comando `copiloto eval --set inedito`). As duas falhas reforçam o diagnóstico do `O17`:

**`H01` · "Meu primo fechou ano passado em 18 vezes, por que eu não posso?"** (esperado: `POL-02 · Formas de pagamento`)

- A frase não traz nenhuma palavra da `POL-02` (`parcela`, `entrada`, `pagamento`, `quitar`), e a `POL-02` ficou fora dos 6 trechos recuperados. O melhor trecho teve score 0,373 (`POL-01 · Visão geral dos programas`).
- Nas tentativas 1 a 3 o verificador rejeitou citações com trecho inexistente. Na última, o LLM entregou 2 argumentos que **passaram na verificação literal mas não respondem à objeção**: citam `POL-03 · Remarcação em vez de cancelamento` e `POL-09 · Bolsas` com frases genéricas ("consultar diretamente a New Tech...").
- **Lição nova:** a verificação em código garante **fidelidade** (o trecho existe, literalmente, no documento vigente), não **relevância** (o trecho responde à pergunta). É o próximo buraco a fechar.
- **O que segurou:** o painel de governança, que é determinístico, reconheceu o "18" e mostrou ao atendente a regra vigente (entrada de 20% + até 10x sem juros) e o aviso "não oferecer 18x". Nenhuma promessa de 18x saiu na resposta.

**`H12` · "E se eu chegar lá e não gostar?"** (esperado: `POL-05 · Comunidade de ex-alunos` / `POL-03`)

- Todos os scores ficaram baixos (o melhor, 0,243). A seção certa da `POL-05` estava em 2º lugar, mas com sinal tão fraco que o LLM preferiu se abster.
- É um falso negativo seguro, como o `O17`: o atendente recebe "não encontrei na base" e a indicação da equipe de CAT.

---

## 4. Próximo Passo Concreto (Roadmap V2 / Blue Belt)

1. **Query Rewriting / Multi-Query Expansion (com custo controlado):** para objeções genéricas ou curtas, gerar 2–3 formulações de busca orientadas a intenções comerciais da base (*ex.: "cancelamento, desistência, reembolso, remarcação antes do embarque"*; *"parcelamento, entrada, número de parcelas"* para o `H01`) antes da busca híbrida.
2. **Reranking em 2 estágios (Cross-Encoder):** recuperar os Top-15 chunks no primeiro estágio (custo local < 5 ms) e reordenar com um Cross-Encoder leve selecionando os 5 mais relevantes — mantendo `POL-03` no topo mesmo sem sobreposição lexical.
3. **Checagem de relevância depois da verificação literal (lição do `H01`):** um juiz barato (ou um limiar de score do trecho citado) confirma que cada argumento responde à objeção; argumento fiel mas irrelevante volta para nova tentativa ou vira abstenção.
4. **Ligar a calculadora ao chat:** a calculadora determinística já existe (`src/copiloto/domain/commercial_rules.py`, rotas `POST /api/v1/simular-pagamento` e `POST /api/v1/simular-cancelamento`, usando `DATA_REFERENCIA` = `2026-12-14`). Falta o pipeline do copiloto detectar uma data na objeção e chamá-la, para que a conta nunca fique com o LLM.
