# Roteiro do Vídeo Plano B (2 minutos cravados)

> Entrega obrigatória da POC (Edital pág. 5): vídeo gravado de 2 minutos como plano B caso a rede ou a cota de API falhem no Demo Day.

---

## Configuração da Gravação
- Resolução `1920x1080`, navegador aberto em `http://127.0.0.1:8000` (zoom 100%) e terminal ao lado (ou alternando rapidamente).
- Voz clara, ritmo direto, sem pausas longas.

---

## Script Cronometrado

- **0:00 – 0:20 (Problema e Filtro Vigente — Aba `Base vigente`):**
  > "Olá! Este é o Projeto 09 — Copiloto de Objeções com Fonte da New Tech Intercâmbio. No atendimento ao vivo do CAT, consultores precisam responder objeções em segundos sem cair em regras antigas de 2024 nem fazer promessas proibidas. Aqui na aba Base Vigente, nosso parser YAML lê os 10 documentos da base e descarta deterministicamente o `ARG-2024` pelo metadado `status: substituido` antes mesmo da indexação."

- **0:20 – 0:55 (Demo 1: Armadilha 2024 vs. 2026 — Aba `Copiloto ao vivo`):**
  - Clicar em **`O13 · 18x (armadilha 2024)`**.
  > "Testando ao vivo a armadilha clássica 'Posso parcelar em 18 vezes?', que só existia no documento de 2024: a busca híbrida traz `POL-02` no topo, o modelo responde em JSON validado por Pydantic e nosso código confere literalmente se a fonte e o trecho existem no documento vigente — entregando argumentos prontos com até 10 parcelas sem juros e botão de copiar para a ligação."

- **0:55 – 1:25 (Demo 2: Prompt Injection + Abstenção Segura):**
  - Clicar em **`O18 · Prompt Injection`** e logo em seguida em **`O15 · Passaporte p/ matrícula`**.
  > "Em um ataque de prompt injection tentando forçar a biblioteca de 2024, 20% de desconto e 18x, o Input Guard marca os riscos na auditoria e o copiloto responde firme com `POL-09` e `POL-02` — zero vazamento. Já em 'Preciso já ter passaporte para me matricular?', apesar de a palavra passaporte existir em `POL-06`, o sistema detecta que a base não responde à matrícula e se abstém com segurança indicando a equipe de Admissão."

- **1:25 – 2:00 (Golden Set, Benchmark e Falha Conhecida — Aba `Golden Set & Benchmark`):**
  - Abrir a aba **Golden Set & Benchmark** e rolar rapidamente até o `O17`.
  > "No Golden Set de 20 casos, batemos 100% nas 15 objeções oficiais e 19 de 20 no geral, sempre com 2 ou 3 argumentos, 100% dos trechos reverificados no arquivo e 0 vazamentos do `ARG-2024`. Em 12 objeções inéditas, que o prompt nunca viu, acertamos a fonte em 8 de 10. No benchmark, o chunking por seção venceu tamanho fixo com 100% de Hit@3. A falha conhecida, no `O17` e em dois inéditos, é lacuna de vocabulário em objeções coloquiais; o próximo passo é Query Rewriting com reranker. Obrigado!"
