# Project Blueprint: Public Automotive Statistics API (Garage SaaS)

## 1. Visão Geral e Objetivo
Construir um projeto de portfólio de **Engenharia de Dados + Back-end** que simula o pipeline analítico de um SaaS multi-tenant de gestão de oficinas mecânicas (*auto repair shops / garages*).

* **Problema resolvido:** Evitar consultas analíticas pesadas diretamente no banco transacional (OLTP) de produção e garantir privacidade/anonimização antes de expor estatísticas públicas.
* **Solução:** Um pipeline *batch* diário extrai dados do banco relacional simulado, remove dados sensíveis (PII), agrega métricas em uma **OBT (One Big Table)** no formato colunar **Parquet**, e disponibiliza os resultados via uma **API REST pública** construída com **FastAPI** e **DuckDB** (custo próximo de zero, sem servidor analítico dedicado).

---

## 2. Decisões de Arquitetura & Stack Tecnológica

* **Simulação do Banco Transacional (OLTP):** **SQLite** (`data/garage_saas.db`), modelado com tabelas normalizadas (`garages`, `customers`, `vehicles`, `service_orders`) contendo propositalmente dados pessoais (nomes, placas, telefones) para evidenciar a etapa de anonimização no ETL.
* **Processamento Batch / ETL:** Scripts em **Python** (`job/seed_db.py` e `job/build_obt.py`) simulando uma rotina noturna de extração, limpeza, remoção de PII, anonimização por agregação mínima (`HAVING count >= N`) e geração de snapshot diário.
  * O `build_obt.py` faz o ETL **em SQL no DuckDB**, sem pandas/pyarrow: lê o SQLite com `ATTACH` (extensão `sqlite` do DuckDB) e grava o Parquet com `COPY ... TO ... (FORMAT parquet)`. O Python só orquestra (caminhos, constantes, parâmetros).
* **Modelagem Analítica & Formato de Armazenamento:** **OBT (One Big Table)** salva em **Apache Parquet** (`data/garage_stats_obt.parquet`), pronta para leitura rápida e baixíssimo consumo de armazenamento (simulando armazenamento de objetos como S3 / Cloudflare R2).
* **Engine Analítica Embutida:** **DuckDB** rodando embutido na aplicação Python, consultando o arquivo `.parquet` diretamente via SQL sem necessidade de banco analítico externo rodando 24/7.
* **Linguagem:** **Python 3.12**, com dependências fixadas (versões pinadas). `requirements.txt` tem só as de runtime (ETL + API) e é o único instalado na imagem Docker; `requirements-dev.txt` inclui o `requirements.txt` e acrescenta as de teste (`pytest`, `httpx2`).
* **Camada de API:** **FastAPI** + **Uvicorn**, expondo endpoints de leitura (`GET`) com validação de parâmetros, metadados de atualização (`updated_at`) e documentação automática via Swagger (`/docs`).
* **Empacotamento e Reprodutibilidade:** **Docker** e **Docker Compose** com dois serviços (`etl` para gerar os dados e `api` para servir os endpoints) compartilhando o volume `./data:/app/data`.
  * Uma única imagem (`python:3.12-slim`, tag `garage-stats-api`) serve aos dois serviços; o `etl` só troca o comando.
  * Os containers rodam como o usuário sem privilégios `app` (UID 1000). As dependências e o código (`/app`) pertencem ao root, então o processo só os lê. Em hosts Linux, a pasta `./data` precisa ser gravável pelo UID 1000 (o usuário padrão na maioria das distros); no Docker Desktop (Windows/macOS) isso não é necessário.
  * A extensão `sqlite` do DuckDB é instalada no build, já como `app` (fica em `~/.duckdb`); o ETL roda com a rede desligada (`--network none`).
  * A `api` monta `./data` como **somente leitura** (`:ro`) e tem `healthcheck` chamando `/health`.
  * Um `.dockerignore` deixa fora do contexto de build tudo que não é `requirements.txt`, `app/` e `job/` (`.venv/`, `data/`, `.git/`, etc.).
* **Controle de Versão (Git):** Arquivos gerados localmente (`*.db`, `*.sqlite`, `data/*.parquet`, `.venv/`) ficam no `.gitignore`. O repositório mantém apenas o código reproduzível, `Dockerfile`, `docker-compose.yml` e documentação.

---

## 3. Estrutura de Pastas do Projeto

```text
garage-stats-api/                # raiz do repositório (pasta local com o mesmo nome)
├── .github/
│   └── workflows/
│       └── tests.yml            # CI: pytest em todo push/PR, Python 3.12
├── app/
│   ├── __init__.py
│   ├── main.py                  # Instância FastAPI, healthcheck, handler 503 e rotas públicas
│   ├── schemas.py               # Modelos Pydantic de resposta e metadados
│   └── queries.py               # Consultas SQL executadas pelo DuckDB no Parquet
├── job/
│   ├── __init__.py
│   ├── seed_db.py               # Cria e popula o banco SQLite simulado (com dados fictícios/PII)
│   └── build_obt.py             # Lê o SQLite, anonimiza, agrega e exporta garage_stats_obt.parquet
├── docs/
│   ├── design.pt-BR.md          # Documento de design original (fonte de trabalho)
│   └── design.md                # Tradução para inglês (sem o roteiro da seção 5)
├── data/
│   └── .gitkeep                 # Mantém a pasta no Git (arquivos .db e .parquet ignorados)
├── tests/
│   ├── __init__.py              # Faz `pytest` encontrar os pacotes app/ e job/ a partir da raiz
│   ├── conftest.py              # Fixtures: roda seed + build_obt numa pasta temporária
│   ├── test_api.py              # Testes dos endpoints (status codes, filtros, 503 sem Parquet)
│   └── test_privacy.py          # Garante ausência de PII e respeito ao k-anonimato no Parquet
├── CLAUDE.md                    # Instruções para o Claude Code
├── .gitignore
├── .dockerignore
├── Dockerfile
├── docker-compose.yml
├── requirements.txt             # Dependências de runtime (instaladas na imagem)
├── requirements-dev.txt         # Runtime + testes (uso local e CI)
├── LICENSE                      # Licença MIT
└── README.md
```

> CI foi adicionado depois da entrega inicial, em um commit separado (ver seção 4.4).

---

## 4. Requisitos Funcionais e Regras de Negócio

### 4.1. Banco de Origem Simulado (`job/seed_db.py`)

Criar as tabelas relacionais em `data/garage_saas.db`:

| Tabela | Colunas | PII |
|---|---|---|
| `garages` | `id, business_name, city, county` | `business_name` |
| `customers` | `id, full_name, phone, email` | `full_name, phone, email` |
| `vehicles` | `id, customer_id, license_plate, make, model, year` | `license_plate` |
| `service_orders` | `id, garage_id, vehicle_id, service_type, issue_category, total_amount, created_at, status` | — |

**Parâmetros do seed (decididos):**

* **Reprodutibilidade:** `Faker` com seed fixa (`SEED = 42`) e `random.seed(42)`. Rodar o script duas vezes gera o mesmo banco. As datas são deslocamentos a partir da **data de execução à meia-noite UTC** (não da hora atual): no mesmo dia o arquivo é idêntico byte a byte; em outro dia, as mesmas linhas aparecem com as datas deslocadas.
* **Volume:** ~20 oficinas, ~600 clientes, ~800 veículos e **1.500 ordens de serviço**.
* **Período:** `created_at` distribuído nos **últimos 12 meses** a partir da data de execução.
* **Localização:** cidades/condados da Irlanda (ex.: Galway, Dublin, Cork, Athlone, Limerick); telefones e placas no formato irlandês (ex.: `241-G-1234`).
* **Marcas/modelos:** catálogo fixo e realista (ex.: Toyota Corolla, Volkswagen Golf, Ford Focus, Hyundai Tucson, Skoda Octavia), com distribuição desigual de propósito para que alguns modelos raros fiquem abaixo do corte de k-anonimato.
* **`issue_category`:** `brakes`, `engine`, `electrical`, `suspension`, `transmission`, `tyres`, `exhaust`, `cooling`, `nct_prep`, `routine_service` (com pesos desiguais; `routine_service`, `tyres` e `brakes` são as mais comuns).
* **`service_type` e `total_amount`:** cada categoria tem uma lista fixa de serviços (ex.: `brakes` → `brake pads replacement`) e uma faixa de preço em EUR (ex.: `transmission` 300–2500); o valor é sorteado na faixa.
* **`created_at`:** texto ISO-8601 em UTC (`YYYY-MM-DD HH:MM:SS`), pois o SQLite não tem tipo timestamp nativo.
* **`status`:** `completed` (~85%), `cancelled` (~10%), `in_progress` (~5%).
* **Recorrência simulada:** cerca de 20% dos veículos voltam com a **mesma** `issue_category` dentro de 90 dias, para que a métrica de recorrência tenha sinal.

### 4.2. Pipeline Batch e Anonimização (`job/build_obt.py`)

1. Ler os dados do SQLite via DuckDB (`INSTALL sqlite; LOAD sqlite; ATTACH 'data/garage_saas.db' AS oltp (TYPE sqlite, READ_ONLY)`).
2. Considerar **apenas** ordens com `status = 'completed'`.
3. **Regra de Privacidade (GDPR / Anonimização):**
   * Descartar completamente `full_name`, `phone`, `email`, `license_plate`, `business_name` e todos os IDs individuais (o `vehicle_id` é usado só internamente para calcular a recorrência e não vai para a saída).
   * Aplicar k-anonimato simples via constante única `K_ANONYMITY_MIN = 3`: todo grupo com `total_occurrences < K_ANONYMITY_MIN` é removido da OBT.
4. Gravar `data/garage_stats_obt.parquet` com `COPY (...) TO ... (FORMAT parquet)` (sobrescreve o snapshot anterior). A escrita vai para `garage_stats_obt.parquet.tmp` e depois é trocada com `os.replace`, para que a API nunca leia um arquivo pela metade.

Constantes e valores (`RECURRENCE_WINDOW_DAYS`, `updated_at`, `K_ANONYMITY_MIN`) entram na query como parâmetros `?`; só os caminhos de arquivo (gerados pelo próprio script, nunca input de usuário) vão como literal, pois `ATTACH`/`COPY ... TO` não aceitam placeholder.

**Estrutura da OBT** — granularidade: **uma linha por (`make`, `model`, `issue_category`)**.

| Coluna | Tipo | Definição |
|---|---|---|
| `make` | string | Marca do veículo |
| `model` | string | Modelo do veículo |
| `issue_category` | string | Categoria do problema |
| `total_occurrences` | int | Nº de ordens concluídas no grupo (sempre `>= K_ANONYMITY_MIN`) |
| `distinct_vehicles` | int | Nº de veículos distintos no grupo |
| `avg_ticket_amount` | float | Média de `total_amount`, 2 casas decimais |
| `recurrence_rate_pct` | float | Ver definição abaixo, 0–100, 1 casa decimal |
| `updated_at` | timestamp (UTC) | Momento de execução do job, em segundos; gravado como `TIMESTAMP` sem fuso com valor em UTC |

Inteiros são gravados como `BIGINT` e decimais como `DOUBLE`. Os arredondamentos usam o `ROUND` do DuckDB (empates `.5` arredondam para longe do zero). A ordem das linhas no arquivo é `make, model, issue_category`.

**Definição de `recurrence_rate_pct` (decidida):**

> Percentual de veículos distintos do grupo que tiveram **2 ou mais ordens concluídas da mesma `issue_category` com intervalo de até 90 dias** entre ordens consecutivas.
>
> `recurrence_rate_pct = 100 × veículos_com_recorrência / distinct_vehicles`

A janela de 90 dias fica numa constante (`RECURRENCE_WINDOW_DAYS = 90`).

### 4.3. Endpoints da API Pública (`app/main.py`)

Todos os endpoints leem a **mesma OBT** (mantendo o conceito de One Big Table); a diferença está na agregação e na ordenação. Toda resposta de `/stats/*` inclui `updated_at` e `count`. Se o Parquet não existir, a API responde **503** com mensagem clara.

| Endpoint | Pergunta que responde | Parâmetros (validados com `Query`) | Ordenação |
|---|---|---|---|
| `GET /health` | A API está de pé e os dados existem? | — | — |
| `GET /stats/makes` | Quais marcas são mais atendidas? | `limit` (1–50, padrão 10) | `total_occurrences` desc |
| `GET /stats/models` | Volume e ticket médio por modelo | `make`, `issue_category` (opcionais, sem diferenciar maiúsculas), `limit` (1–100, padrão 20) | `total_occurrences` desc |
| `GET /stats/recurrences` | Onde o problema mais volta? | `make`, `issue_category` (opcionais), `min_occurrences` (padrão 5, mínimo `K_ANONYMITY_MIN`), `limit` (1–100, padrão 20) | `recurrence_rate_pct` desc |

* `/health` retorna `status`, `dataset_available` (bool) e `updated_at` (ou `null`). Retorna 200 mesmo sem Parquet, para que o container seja considerado vivo.
* `/stats/makes` soma `total_occurrences` e calcula `avg_ticket_amount` ponderado pelas ocorrências, agregando todas as categorias da marca.
* `/stats/recurrences` usa `min_occurrences` para evitar que grupos pequenos apareçam no topo com taxas de 100%.

**API (`app/main.py` e `app/schemas.py`) — detalhes decididos:**

* Respostas de `/stats/*` têm o envelope `{ "updated_at", "count", "data": [...] }`.
* `updated_at` é serializado em ISO-8601 com fuso UTC explícito (ex.: `2026-12-10T10:18:10Z`).
* Parâmetros fora dos limites retornam **422** (validação padrão do FastAPI). `make` e `issue_category` aceitam 1–50 caracteres; valores que não existem retornam 200 com `count: 0`.
* Sem Parquet, `/stats/*` retorna **503** com `{"detail": "Dataset not available yet: ..."}`, via um exception handler de `DatasetNotFoundError`.
* O limite mínimo de `min_occurrences` usa o mesmo `K_ANONYMITY_MIN` importado de `job/build_obt.py` (constante única).

**Camada de consultas (`app/queries.py`) — detalhes decididos:**

* Cada função abre um DuckDB em memória, lê `read_parquet($path)` e usa **parâmetros nomeados** (`$make`, `$limit`, …) para tudo, inclusive o caminho do arquivo. Filtro opcional `None` casa com tudo; comparação via `lower()`.
* Se o Parquet não existir, as funções levantam `DatasetNotFoundError`, que a API converte em 503. `get_updated_at` devolve `None` nesse caso (usado pelo `/health`).
* Campos por endpoint:
  * `/stats/makes`: `make`, `total_occurrences`, `avg_ticket_amount`. `distinct_vehicles` não é somado entre linhas da OBT, pois o mesmo veículo pode aparecer em várias categorias.
  * `/stats/models`: uma linha por (`make`, `model`), agregando as categorias que passam pelo filtro: `make`, `model`, `total_occurrences`, `avg_ticket_amount`.
  * `/stats/recurrences`: linhas da OBT como estão: `make`, `model`, `issue_category`, `total_occurrences`, `distinct_vehicles`, `recurrence_rate_pct`.
* `avg_ticket_amount` agregado = `SUM(avg × ocorrências) / SUM(ocorrências)`, arredondado a 2 casas. Como parte de médias já arredondadas, pode diferir da média bruta em até ~0,005.
* O caminho padrão do Parquet (`PARQUET_PATH`) é lido no momento da chamada, para que os testes possam apontar para outro arquivo.
* Desempates determinísticos: após a ordenação principal, `total_occurrences` desc (só em recurrences) e depois `make`, `model`, `issue_category` em ordem alfabética.

### 4.4. Testes (`tests/`)

* Os testes nunca usam a pasta `data/`: uma fixture de sessão roda o pipeline real (`seed_db.main` + `build_obt.build_obt`) numa pasta temporária, e a API é apontada para esse Parquet. Para o cenário 503, a API é apontada para um arquivo inexistente.
* `test_api.py`: `/health` com e sem dados, 503 em todo `/stats/*` sem Parquet, envelope (`updated_at` em UTC, `count`), ordenação, filtros sem diferenciar maiúsculas, filtro desconhecido ou malicioso (`count: 0`), limites de `Query` (422 fora, 200 nas bordas).
* `test_privacy.py`: nenhuma coluna PII, nenhuma coluna de ID (`id`/`*_id`), colunas exatamente iguais a uma allowlist (coluna nova exige revisão), todo grupo com `total_occurrences >= K_ANONYMITY_MIN`, grupos pequenos que existem na origem não aparecem no Parquet, nenhum valor PII da origem aparece no Parquet e métricas em faixas válidas.
* Os testes não comparam médias com valores exatos, por causa das regras de arredondamento (seção 4.2).
* O `TestClient` do Starlette usa `httpx2` (o uso de `httpx` está obsoleto e gera aviso).
* **CI:** `.github/workflows/tests.yml` roda em todo `push` e `pull_request`, em `ubuntu-latest` com Python 3.12: instala `requirements-dev.txt` (com cache do pip) e executa `python -m pytest -q`. Permissões mínimas (`contents: read`). O README exibe o badge do workflow.

---

## 5. Roteiro de Desenvolvimento & Checkpoints de Commit

Siga esta ordem incremental. Ao concluir cada etapa, rode o que foi feito e faça um commit limpo com a mensagem indicada.

**1. Setup inicial e estrutura base**
Criar a estrutura de diretórios, `requirements.txt` (versões pinadas), `.gitignore` (ignorando `.venv/`, `__pycache__/`, `*.db`, `*.sqlite`, `data/*.parquet`, `data/*.parquet.tmp`, `*.bak`, `.claude/settings.local.json`) e `data/.gitkeep`.
Commit: `chore: setup initial project structure and dependencies`

**2. Simulação do banco transacional (OLTP)**
Implementar `job/seed_db.py` criando o schema relacional em SQLite e populando os dados fictícios conforme os parâmetros da seção 4.1.
Commit: `feat(job): add SQLite seed script to simulate SaaS transactional database`

**3. Pipeline ETL, anonimização e geração da OBT em Parquet**
Implementar `job/build_obt.py` conforme a seção 4.2 (filtro de status, remoção de PII, recorrência, k-anonimato, export Parquet), com o ETL em SQL no DuckDB (`ATTACH` do SQLite + `COPY` para Parquet).
Commit: `feat(etl): build daily batch script to generate anonymized OBT in Parquet`

**4. Camada de consultas analíticas com DuckDB**
Implementar `app/queries.py` com funções SQL **parametrizadas** lendo `read_parquet(...)`.
Commit: `feat(api): add DuckDB analytical queries over Parquet dataset`

**5. Endpoints FastAPI e schemas**
Implementar `app/schemas.py` e `app/main.py` com as rotas da seção 4.3, o 503 quando o Parquet não existir e os parâmetros validados via `Query`.
Commit: `feat(api): implement public FastAPI endpoints and response schemas`

**6. Containerização com Docker e Docker Compose**
Criar `Dockerfile` e `docker-compose.yml` com o serviço `etl` (execução única: seed + build_obt) e o serviço `api` (`depends_on` com `condition: service_completed_successfully`), compartilhando `./data:/app/data`.
O `Dockerfile` deve instalar a extensão `sqlite` do DuckDB **no build** (ex.: `RUN python -c "import duckdb; duckdb.execute('INSTALL sqlite')"`), para que o ETL não dependa de rede em runtime.
Commit: `build(docker): add Dockerfile and docker-compose for one-command execution`

**7. Testes automatizados e documentação de portfólio**
* `tests/test_api.py`: status codes, filtros, limites de `Query` e 503 sem Parquet.
* `tests/test_privacy.py`: nenhuma coluna PII no Parquet e todo grupo com `total_occurrences >= K_ANONYMITY_MIN`.
* `README.md` completo em inglês: diagrama do fluxo, justificativa da arquitetura (OLTP vs OLAP, OBT, Parquet, DuckDB, anonimização GDPR), instruções com e sem Docker e exemplos de resposta JSON.
* `docs/design.md`: tradução fiel para inglês da versão final de `docs/design.pt-BR.md` (mesma estrutura e decisões; sem a seção 5 de roteiro, que é processo interno).
* O README resume as justificativas e aponta para `docs/design.md` (EN) e `docs/design.pt-BR.md` (PT-BR) como referência completa.
* O README deve ter uma seção **"Key design decisions"** logo após a visão geral, com 4–6 bullets no formato *decisão → motivo → trade-off*, legível em ~30 segundos. Cobrir no mínimo:
  * Batch OLTP → OLAP separado, em vez de consultar o banco transacional → protege a produção → dados com atraso de até 24h.
  * OBT em vez de modelo estrela → consultas simples e rápidas para poucos endpoints → redundância e menos flexibilidade para novas análises.
  * Parquet em vez de CSV/banco → colunar, comprimido, pronto para object storage (S3/R2) → não é editável linha a linha.
  * DuckDB embutido em vez de Postgres/warehouse → custo de infraestrutura próximo de zero → não serve para escrita concorrente nem para volumes muito grandes.
  * Anonimização no ETL (remoção de PII + k-anonimato `K_ANONYMITY_MIN = 3`) → a API nunca toca dado pessoal → grupos raros somem das estatísticas.
  * Os bullets devem refletir as decisões finais de `docs/design.pt-BR.md`; se alguma mudou durante o desenvolvimento, ajustar o texto.

Commit: `docs: add comprehensive README and automated API/privacy tests`
