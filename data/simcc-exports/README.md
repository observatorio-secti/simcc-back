# `data/simcc-exports`

Diretório reservado para os arquivos de exportação do Power BI (`.csv`, `.csv.gz`, `.xlsx`, `.png`) pré-gerados e servidos diretamente pelo Nginx em produção.

## Como funciona

- Os arquivos gerados aqui **não são versionados** no Git (ver `.gitignore`).
- Em produção, o Nginx aponta para este diretório com `gzip_static on` e `try_files` com fallback para a API (`@simcc_api`).
- A rota legada `/simcc/api/dim_titulacao.csv` entrega `dim_titulacao.xlsx` e possui tratamento específico no Nginx.
- Ao gerar arquivos neste diretório no servidor, garanta permissão de leitura (`644`) e travessia (`+x` nos diretórios pais) para o usuário do Nginx (`www-data`).
