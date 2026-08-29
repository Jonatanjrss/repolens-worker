# RepoLens Worker — Especificação

Este documento é normativo: descreve o comportamento esperado. O estado de implementação e as
pendências verificáveis ficam em `CHECKLIST.md`.

## Padrões comuns obrigatórios

- Python 3.13, `pyproject.toml` e ambiente local em `.venv`.
- Código e documentação técnica em inglês; o README operacional pode estar em português.
- Mypy em modo estrito; Ruff para lint e formatação.
- Pytest com testes unitários e de integração separados e cobertura mínima de 85%.
- Commits pequenos, semânticos e compatíveis com Conventional Commits.
- GitHub Actions executando lint, formatação, tipos, testes e build.
- O pacote instalável deve usar metadados PEP 621, versão com fonte única, licença SPDX, README
  compatível com PyPI e produzir wheel e source distribution válidos.
- Dependabot e análise de segurança do GitHub habilitados.
- Pre-commit, `.editorconfig`, `.gitignore`, licença MIT, guia de contribuição, política de
  segurança e changelog.
- Nenhum segredo, token ou dado pessoal versionado. Manter apenas valores locais não sensíveis em
  `.env.example`; arquivos `.env` reais devem ser ignorados.
- Logs estruturados, erros úteis e validação em todas as fronteiras.
- Dependências externas encapsuladas por interfaces pequenas e substituíveis em testes.
- Evitar abstrações especulativas, novos bancos/microserviços e recursos fora do escopo.

## Distribuição do pacote

- O nome canônico da distribuição é `repolens-worker`; o pacote importável é `repolens_worker`.
- A versão pública é definida por `repolens_worker.__version__` e segue versionamento compatível
  com PEP 440.
- Python 3.13 é declarado tanto nos metadados quanto nas ferramentas de qualidade e release.
- O wheel deve ser puro Python e o source distribution deve conter licença, README, changelog,
  documentação operacional e scripts locais necessários para reproduzir o projeto.
- Todo release deve executar build isolado e `twine check --strict` antes do upload.
- A mesma saída de build validada no TestPyPI deve ser promovida ao PyPI, sem rebuild intermediário.
- A publicação automatizada deve usar OIDC Trusted Publishing; nenhum token do PyPI é armazenado
  no repositório ou nas mensagens do worker.
- Uma release do GitHub só pode publicar quando a tag `v<versão>` coincide com a versão do pacote.

## Resumo

Serviço assíncrono que recebe uma solicitação de análise, clona um repositório público em ambiente
temporário, executa RepoLens Core sem executar código do checkout e publica o relatório no
RepoLens API.

## Objetivo profissional

Demonstrar integração entre sistemas, processamento assíncrono, idempotência, retries, isolamento,
segurança, observabilidade e contratos versionados.

## Topologia

```text
Dramatiq worker
  ├── Redis: fila, estado e claims
  ├── GitHub público: clone HTTPS raso
  ├── RepoLens Core: análise local somente leitura
  └── RepoLens API: ingestão HTTP autenticada
        └── PostgreSQL: persistência da API
```

O worker não possui banco próprio. No ambiente local, Compose sobe PostgreSQL, Redis, API e worker.
O pacote `repolens-api` é uma dependência instalada via `pip`, mas o worker mantém a integração em
HTTP e não importa componentes internos da API no fluxo de processamento. No Compose, um serviço
separado executa o pacote publicado da API.

## Contrato de entrada v1

Campos obrigatórios:

- `version`: inteiro com valor `1`;
- `job_id`: chave estável de idempotência;
- `repository_url`: URL HTTPS de repositório público permitido;
- `ref`: branch ou ref solicitada;
- `requested_at`: timestamp ISO-8601 com timezone;
- `attempt`: inteiro não negativo, iniciado em zero.

Campo opcional:

- `commit`: SHA hexadecimal de 40 a 64 caracteres que fixa o commit a analisar.

Credenciais da API nunca fazem parte da mensagem. `REPO_PROJECT_ID` e `REPO_API_TOKEN` são
fornecidos ao processo do worker por ambiente.

## Escopo funcional

- validar o contrato antes de qualquer I/O de repositório;
- permitir inicialmente apenas HTTPS em `github.com` e `www.github.com`;
- rejeitar credenciais, porta insegura, IP literal, query, fragmento e path inválido;
- clonar com profundidade limitada, comandos estruturados, timeout e limites de recursos;
- resolver, validar e registrar o commit exato;
- garantir idempotência por `job_id` e pelo par projeto/commit resolvido;
- analisar com RepoLens Core sem importar ou executar código do checkout;
- converter o relatório Core para o contrato de ingestão da API;
- publicar de forma autenticada em `POST /v1/projects/{project_id}/runs`;
- repetir apenas falhas transitórias, com backoff exponencial, jitter e limite de tentativas;
- encaminhar falhas permanentes e tentativas esgotadas para dead-letter queue;
- remover arquivos temporários em todos os caminhos;
- emitir logs estruturados e métricas de processamento.

## Contrato de saída com RepoLens API

O adaptador deve produzir:

- `commit_sha`: commit resolvido;
- `branch`: `ref` original;
- `score`: pontuação normalizada de 0 a 100;
- `schema_version`: versão suportada pela API;
- `scanned_at`: timestamp com timezone;
- `results`: resultados por regra com status, pontos, evidência e orientação.

Respostas HTTP:

- `200`: repetição idêntica aceita;
- `201`: nova execução criada;
- `409`: mesmo projeto/commit com conteúdo conflitante, erro permanente;
- `429`: falha transitória, respeitando retry/backoff;
- `5xx`, timeout e conexão: falhas transitórias;
- demais `4xx`: falhas permanentes.

O token Bearer deve pertencer ao projeto presente na URL. Um token de outro projeto deve resultar
em `401` e nunca ser automaticamente reutilizado ou registrado.

## Estados do job

`queued`, `running`, `succeeded`, `retry_scheduled`, `failed_permanent`.

Transições permitidas:

```text
queued → running
queued → failed_permanent
running → succeeded
running → retry_scheduled
running → failed_permanent
retry_scheduled → running
retry_scheduled → failed_permanent
```

`succeeded` e `failed_permanent` são terminais. Um job terminal nunca volta a `running`.

## Requisitos técnicos e de segurança

- Python, Dramatiq e Redis, com a escolha justificada em ADR frente a Celery/RQ.
- Estado mínimo no Redis ou na API; nenhum banco adicional do worker.
- Claims atômicos com expiração e reentrada explícita apenas para `retry_scheduled`.
- Cliente HTTP sem redirects e com timeouts separados de conexão e leitura.
- Clonagem sempre com lista de argumentos e `shell=False`.
- Limites de tempo, quantidade de arquivos, checkout e transferência Git.
- Nenhum arquivo do checkout importado, executado ou descompactado pelo worker.
- Container não-root, root filesystem somente leitura, tmpfs e limites de CPU/memória.
- Prometheus ou OpenTelemetry para duração, sucesso, falha, retry e tamanho.
- Logs correlacionados por `job_id`, sem token e sem payload completo.
- Tokens locais persistidos apenas em arquivo ignorado pelo Git e com permissão restrita.

## Ambiente local

- `repolens-api` deve ser instalado via `pip` em versão fixada.
- PostgreSQL e Redis devem ter healthchecks.
- A credencial administrativa padrão `local-admin-key` é apenas para desenvolvimento.
- O bootstrap deve criar projeto/token, capturar ambos sem imprimir o token e iniciar o worker com
  essas credenciais.
- Como a distribuição atual da API não contém migrations, `create_all` é permitido somente no
  Compose local. Produção exige migrations Alembic versionadas.
- O exemplo oficial deve analisar `https://github.com/Jonatanjrss/repolens-core` usando URL pura,
  nunca sintaxe de link Markdown.

## Testes obrigatórios

- unidade para URL, contrato, retry, transições e conversão Core → API;
- integração real com Redis para claims, estados e retry;
- servidor Git/HTTP fake local, sem internet no CI;
- API fake para 200, 201, 409, 429, 500 e timeouts;
- dois workers concorrendo pelo mesmo job e pelo mesmo commit;
- cleanup em sucesso, exceção, timeout e cancelamento;
- smoke Redis → Dramatiq → Core com fixture local;
- fluxo Compose automatizado com RepoLens API e PostgreSQL.

## Critérios de aceite

- uma mensagem duplicada não cria duas análises;
- um retry legítimo não é confundido com job concluído;
- token e projeto compatíveis permitem ingestão; combinação incompatível retorna `401`;
- `200`/`201` encerram o job com sucesso;
- `429` e `5xx` respeitam retry/backoff; demais `4xx` não entram em loop;
- nenhum código do checkout é importado ou executado;
- diretório temporário é removido em todos os caminhos testados;
- falhas terminais chegam à DLQ;
- métricas e logs explicam o destino de cada job sem expor credenciais;
- o fluxo local recomendado cria projeto/token e persiste um relatório com um único comando;
- wheel e source distribution são construídos e validados sem avisos pelo Twine;
- uma instalação do wheel fora do checkout importa `repolens_worker` e expõe
  `repolens-worker-enqueue`.

## Fora do escopo

- repositórios privados;
- execução de testes ou código de terceiros;
- provedores Git além do GitHub público;
- sandbox de código arbitrário;
- painel administrativo;
- gestão de migrations ou ciclo de vida de produção do RepoLens API pelo worker.
