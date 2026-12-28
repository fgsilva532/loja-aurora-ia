# Delivery: from the code to the environment

**English** | [Português](#entrega-do-código-ao-ambiente)

A change in the code reaches production without anyone copying files by hand. Everything is free and runs on GitHub and on your own computer.

```
ON GITHUB
Pull request > tests, evaluation of the answers and a test environment > merged into main
     > image published > released to staging > you approve > released to production

ON THE COMPUTER, every 5 minutes
Is there a released version? > downloads the image > Terraform switches the version > quick test > running
                                                                                          | if it fails, the previous one comes back
```

## What each tool does

| Tool | Role |
|---|---|
| **Docker** | Packs the program with everything it needs. The package is called an image, and a running image is a container |
| **GitHub Actions** | Tests every change, builds the image and keeps the approval |
| **Terraform** | Creates each environment from files: network, database, keys and the API |
| **`deliver.py`** | Runs on the computer, asks GitHub what was released and calls Terraform |

## The environments

| Environment | Address | What it is for |
|---|---|---|
| Development | http://localhost:8000 | The project folder, where the code is changed |
| Staging | http://localhost:8001/chat | Checking the new version before approving it |
| Production | http://localhost:8002/chat | The approved version, the one customers would use |

Staging and production use the same Terraform files. What changes is the name, the port, the network, the database and the keys, which are random for each one.

## Why the computer fetches, instead of GitHub sending

The most common way is to install on the computer a GitHub program that receives orders, called a *self-hosted runner*. GitHub [advises against it in public repositories](https://docs.github.com/en/actions/reference/security/secure-use): anyone can open a pull request, and their code could run on the computer.

Here, the computer only asks one question: which image is released? It receives no orders, opens no ports and stores no GitHub password. What it downloads runs inside a container without administrator powers.

## Installing on the computer

You need Docker and [Terraform](https://developer.hashicorp.com/terraform/install) on Ubuntu (WSL).

```bash
git clone https://github.com/fgsilva532/loja-aurora-ia ~/loja-aurora-entrega
cd ~/loja-aurora-entrega
python3 delivery/deliver.py check
bash delivery/schedule.sh
```

The last command turns on the check every 5 minutes. To turn it off: `bash delivery/schedule.sh --off`.

To use the computer's Ollama in both environments, instead of the simulated mode, create the options file before `check`:

```bash
mkdir -p ~/.local/share/loja-aurora
echo 'ollama = true' > ~/.local/share/loja-aurora/options.tfvars
```

**On GitHub, only once:** in **Settings > Environments**, create `production`, tick **Required reviewers** and choose who approves. Without this, the delivery stops with an error before production.

## Day to day

1. Open a pull request. When the tests are green, merge it into `main`.
2. In a few minutes, the version appears in staging. Check it with `python3 delivery/deliver.py status` and talk to the chat on port 8001.
3. If it is good, open the run in **Actions > Delivery**, click **Review deployments** and approve.
4. Within 5 minutes, the same image is in production.

| Command | What it does |
|---|---|
| `python3 delivery/deliver.py status` | Shows the version of each environment |
| `python3 delivery/deliver.py check` | Looks for new versions now |
| `python3 delivery/deliver.py check --retry` | Tries a rejected version again |
| `python3 delivery/deliver.py rollback` | Takes production back to the previous version |
| `python3 delivery/deliver.py keys production` | Shows the keys of the environment, such as the one for the `/team` screen |
| `docker logs loja-aurora-staging-api` | Shows the API log, with the login code of the fictional customer |

## What blocks a bad version

- **The tests** of the code and the search for known vulnerabilities in the libraries.
- **The evaluation of the answers:** the evaluation questions run in simulated mode, in Portuguese and in English. If any measure drops, the version stops. This catches changes in documents and in the search, but does not measure how Ollama writes; that part is checked in staging.
- **The quick test**, on GitHub and on the computer: the API responds, and the chat cites its source.
- **The order:** production only accepts an image that went through staging on this computer and was approved on GitHub.
- **The fingerprint:** each image is identified by a unique code (`sha256:...`). What was tested is exactly what is installed.

## The Terraform state

Terraform writes down what it created in a state file, which contains the keys of the environments. It is in `~/.local/share/loja-aurora`, outside the project and readable only by its owner. Never send it to GitHub.

To see what would change without changing anything, there is `terraform plan`. Changes in `delivery/environments` do not arrive by themselves: run `git pull` in the `~/loja-aurora-entrega` folder. This is on purpose, because these files control the computer's Docker.

## Limits

- Switching versions takes the environment down for a few seconds. If the new version does not even start, going back takes about 4 minutes.
- Each environment uses its own SQLite database, with the fictional data. The orders do not come from Odoo, and the n8n emails are off in these environments.
- Going back switches the program, not the database. That is why a change that renames tables copies the data to a new file, as the change to English names did (`loja.db` to `store.db`): the previous version keeps working with its own file. What is saved after going back stays only in the old file.
- With the computer off, nothing is delivered. The released version waits.
- In a company, the Terraform files would point to a cloud. The idea is the same, but the resources would be rewritten.

The environments used to be called `homologacao` and `producao`. `rename_environments.py` took their data and keys to the current names, and is only needed once.

---

# Entrega: do código ao ambiente

[English](#delivery-from-the-code-to-the-environment) | **Português**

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
