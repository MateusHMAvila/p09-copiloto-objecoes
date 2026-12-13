# Benchmark de Chunking: Seção `##` vs. Tamanho Fixo (P09)

- **Executado em:** `2026-12-13T02:00:22.913115+00:00`
- **Provedor / Embeddings:** `openai` (`text-embedding-3-small`)
- **Vencedor técnico:** `section`

## Comparativo Quantitativo (Recuperação Híbrida sobre Casos Respondíveis do Golden Set)

| Métrica | Por Seção `##` (`section`) | Tamanho Fixo 450/90 (`fixed`) |
|---|---|---|
| **Total de chunks vigentes** | 44 | 42 |
| **Tamanho médio do chunk (chars)** | 278.2 | 423.8 |
| **Hit@1 (fonte correta no topo)** | **88.2%** | 88.2% |
| **Hit@3 (fonte correta no top 3)** | **100.0%** | 94.1% |
| **Hit@5 (fonte correta no top 5)** | **100.0%** | 100.0% |
| **MRR (Mean Reciprocal Rank)** | **0.9314** | 0.9265 |

## Conclusão Arquitetural

1. **Integridade semântica e citação exata:** O chunking por seção `##` preserva tabelas inteiras (ex.: tabelas de descontos, prazos de reembolso e idiomas exigidos) sem cortar linhas ao meio, garantindo correspondência direta com o título da seção citado na resposta (`Fonte: POL-02, Formas de pagamento`).
2. **Precisão na auditoria literal:** Como o verificador em código exige que o trecho citado exista literalmente na seção recuperada, cortes arbitrários por tamanho fixo fragmentam frases e tabelas, aumentando o risco de rejeição na auditoria ou perda de contexto.
3. **Decisão adotada em produção na POC:** Mantemos **chunking por seção `##`** como padrão, deixando o modo `fixed` preservado para reprodução do benchmark.
