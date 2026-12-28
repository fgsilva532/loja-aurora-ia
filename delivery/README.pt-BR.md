# Entrega: do código ao ambiente

[English](README.md) | **Português**

Uma mudança no código chega à produção sem ninguém copiar arquivos à mão. Tudo é grátis e roda no GitHub e no próprio computador.

```
NO GITHUB
Pull request > testes, avaliação das respostas e um ambiente de teste > entra na main
     > imagem publicada > liberada para staging > você aprova > liberada para production

NO COMPUTADOR, a cada 5 minutos
Há versão liberada? > baixa a imagem > Terraform troca a versão > teste rápido > fica no ar
                                                                       | se falhar, volta a anterior
```

## O que cada ferramenta faz

| Ferramenta | Papel |
|---|---|
| **Docker** | Empacota o programa com tudo de que ele precisa. O pacote se chama imagem, e uma imagem rodando é um contêiner |
| **GitHub Actions** | Testa cada mudança, monta a imagem e guarda a aprovação |
| **Terraform** | Cria cada ambiente a partir de arquivos: rede, banco, chaves e a API |
| **`deliver.py`** | Roda no computador, pergunta ao GitHub o que foi liberado e chama o Terraform |

## Os ambientes

| Ambiente | Endereço | Para que serve |
|---|---|---|
| Desenvolvimento | http://localhost:8000 | A pasta do projeto, onde se mexe no código |
| Homologação (`staging`) | http://localhost:8001/chat | Conferir a versão nova antes de aprovar |
| Produção (`production`) | http://localhost:8002/chat | A versão aprovada, que o cliente usaria |

Homologação e produção usam os mesmos arquivos do Terraform. Mudam o nome, a porta, a rede, o banco e as chaves, que são sorteadas para cada uma.

## Por que o computador busca, em vez de o GitHub enviar

O caminho mais comum é instalar no computador um programa do GitHub que recebe ordens, chamado *self-hosted runner*. O GitHub [desaconselha isso em repositórios públicos](https://docs.github.com/en/actions/reference/security/secure-use): qualquer pessoa pode abrir um pull request, e o código dela poderia rodar no computador.

Aqui, o computador só faz uma pergunta: qual imagem está liberada? Ele não recebe ordens, não abre portas e não guarda senha do GitHub. O que ele baixa roda dentro de um contêiner sem poderes de administrador.

## Instalar no computador

É preciso ter o Docker e o [Terraform](https://developer.hashicorp.com/terraform/install) no Ubuntu (WSL).

```bash
git clone https://github.com/fgsilva532/loja-aurora-ia ~/loja-aurora-entrega
cd ~/loja-aurora-entrega
python3 delivery/deliver.py check
bash delivery/schedule.sh
```

O último comando liga a verificação a cada 5 minutos. Para desligar: `bash delivery/schedule.sh --off`.

Para usar o Ollama do computador nos dois ambientes, em vez do modo simulado, crie o arquivo de opções antes de `check`:

```bash
mkdir -p ~/.local/share/loja-aurora
echo 'ollama = true' > ~/.local/share/loja-aurora/options.tfvars
```

**No GitHub, uma vez só:** em **Settings > Environments**, crie `production`, marque **Required reviewers** e escolha quem aprova. Sem isso, a entrega para com erro antes da produção.

## No dia a dia

1. Abra um pull request. Com os testes verdes, junte à `main`.
2. Em alguns minutos, a versão aparece na homologação. Confira com `python3 delivery/deliver.py status` e converse no chat da porta 8001.
3. Se estiver boa, abra a execução em **Actions > Delivery**, clique em **Review deployments** e aprove.
4. Em até 5 minutos, a mesma imagem está na produção.

| Comando | O que faz |
|---|---|
| `python3 delivery/deliver.py status` | Mostra a versão de cada ambiente |
| `python3 delivery/deliver.py check` | Procura versões novas agora |
| `python3 delivery/deliver.py check --retry` | Tenta de novo uma versão recusada |
| `python3 delivery/deliver.py rollback` | Volta a produção para a versão anterior |
| `python3 delivery/deliver.py keys production` | Mostra as chaves do ambiente, como a da tela `/team` |
| `docker logs loja-aurora-staging-api` | Mostra o registro da API, com o código de login do cliente fictício |

## O que barra uma versão ruim

- **Os testes** do código e a busca por falhas conhecidas nas bibliotecas.
- **A avaliação das respostas:** as perguntas de avaliação rodam no modo simulado, em português e em inglês. Se alguma medida cair, a versão para. Isso pega mudanças de documento e de busca, mas não mede como o Ollama escreve; essa parte se confere na homologação.
- **O teste rápido**, no GitHub e no computador: a API responde, e o chat cita a fonte.
- **A ordem:** a produção só aceita uma imagem que passou pela homologação deste computador e foi aprovada no GitHub.
- **A impressão digital:** cada imagem é identificada por um código único (`sha256:...`). O que foi testado é exatamente o que é instalado.

## O estado do Terraform

O Terraform anota o que criou em um arquivo de estado, que contém as chaves dos ambientes. Ele fica em `~/.local/share/loja-aurora`, fora do projeto e legível só pelo dono. Nunca o envie para o GitHub.

Para ver o que mudaria sem mudar nada, existe o `terraform plan`. Mudanças em `delivery/environments` não chegam sozinhas: rode `git pull` na pasta `~/loja-aurora-entrega`. É de propósito, porque esses arquivos mandam no Docker do computador.

## Limites

- A troca de versão tira o ambiente do ar por alguns segundos. Se a versão nova nem abrir, a volta leva cerca de 4 minutos.
- Cada ambiente usa um banco SQLite próprio, com os dados fictícios. Os pedidos não vêm do Odoo, e os e-mails do n8n estão desligados nesses ambientes.
- Voltar a versão troca o programa, não o banco. Por isso, uma mudança que renomeia tabelas copia os dados para um arquivo novo, como fez a dos nomes em inglês (`loja.db` para `store.db`), e a versão anterior continua funcionando com o arquivo dela. O que for gravado depois de voltar fica só no arquivo antigo.
- Com o computador desligado, nada é entregue. A versão liberada espera.
- Numa empresa, os arquivos do Terraform apontariam para uma nuvem. A ideia é a mesma, mas os recursos seriam reescritos.

Os ambientes já se chamaram `homologacao` e `producao`. O `rename_environments.py` levou os dados e as chaves deles para os nomes atuais e só é necessário uma vez.
