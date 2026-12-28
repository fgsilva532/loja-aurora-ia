# Delivery: from the code to the environment

**English** | [Português](README.pt-BR.md)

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
