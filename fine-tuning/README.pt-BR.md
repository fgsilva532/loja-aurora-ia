# Fine-tuning de um modelo pequeno

[English](README.md) | **Português**

Experimento de aprendizagem, separado do assistente. O assistente continua com o modelo do Ollama e busca as informações nos documentos (RAG). Os exemplos de treino e de teste estão em português, o único idioma do assistente quando o experimento foi feito.

O Qwen3-0.6B foi treinado com LoRA no Google Colab grátis (Tesla T4, 5 minutos de treino, 387 exemplos) para responder no padrão da loja: formato JSON, até duas frases, fecho fixo, fonte citada e encaminhamento do que não sabe. Prazos e valores não são ensinados: mudam de um exemplo para outro, para o modelo ler o trecho em vez de decorar.

[![Abrir no Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/fgsilva532/loja-aurora-ia/blob/main/fine-tuning/fine-tuning-loja-aurora.ipynb)

## Resultado

Medido em 23/12/2026, com as mesmas instruções e os mesmos trechos antes e depois. "Tudo certo" exige formato, tom, fonte ou encaminhamento, e números corretos ao mesmo tempo.

| Tudo certo | Antes | Depois |
|---|---|---|
| test + new_test | 22 de 44 | 41 de 44 |
| destas, tema que entrou no treino | 8 de 21 | 20 de 21 |
| destas, tema que não entrou no treino | 4 de 11 | 9 de 11 |
| destas, devem ir para a equipe | 10 de 12 | 12 de 12 |
| Valores trocados no trecho | 4 de 11 | 11 de 11 |
| dev | 18 de 42 | 38 de 42 |

Todas as respostas estão, em português, em [resultado.json](resultado.json).

## Limites

- **As regras são conferidas por código e não percebem uma frase sem sentido.** Na leitura das 41 aprovadas em test e new_test, duas estão erradas. Em "Meu casaco de couro pode ficar no sol?", o modelo começa com "Sim" e depois manda guardar longe do sol. Em um pedido atrasado, ele diz "recebemos de volta o valor do frete", quando quem recebe é o cliente. No dev, chegou a dizer que não há parcelamento no Brasil.
- **O trecho certo sempre é entregue ao modelo.** Mede-se o modelo, e não a busca. Estes números não se comparam com os de [COMPARISON.md](../evaluation/COMPARISON.md).
- **A perda de validação subiu da primeira para a segunda passada** (0,216 para 0,230), sinal de que o modelo começava a decorar.
- **É uma rodada só, com poucas perguntas.** Quem escreveu os exemplos já conhecia o grupo test. Nenhuma pergunta foi copiada, e as parecidas demais foram trocadas.
