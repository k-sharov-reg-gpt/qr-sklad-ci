# MySklad API connector (read-only) for QR-Sklad

Initial safe integration scaffold. This is a **GET-only** client: it reads product cards and does not create, edit, or delete MySklad data.

## API authentication

MySklad JSON API 1.2 supports access-token authentication via:

`Authorization: Bearer <Access-Token>`

Official docs: https://dev.moysklad.ru/doc/api/remap/1.2/

## Create a dedicated token

1. Log in to the **test** MySklad account first.
2. Open **Settings → Tokens** and create a token for an account user that has product-read permission only, if available.
3. Copy the token once; do not put it in Git, chat, a screenshot, or source code.
4. On the QR-Sklad test VM, store it in a protected environment file (owner-only permissions, e.g. `chmod 600`).

## Run a read-only export

From `QR_Sklad`:

```bash
read -r -s MOYSKLAD_TOKEN
export MOYSKLAD_TOKEN
python3 scripts/moysklad_readonly.py > /tmp/moysklad_products.json
unset MOYSKLAD_TOKEN
```

The script calls `GET /entity/product` with pagination and outputs the raw product records as JSON. The token is read from the environment and never printed. Do not commit the export: it may contain business data.

## Current scope / next phase

- [x] Bearer-token auth
- [x] Paginated read of product cards
- [x] Read one card by MySklad UUID
- [x] No write/delete methods in this client
- [ ] Test against a dedicated MySklad test-account token
- [ ] Normalize MySklad fields and compare against the 100-row Excel import
- [ ] Optional MCP wrapper + HTTPS hosting, after read-only API checks pass

This Python client alone does not connect ChatGPT to the account. To make tools callable from ChatGPT, a hosted MCP endpoint or an available MySklad MCP connector must be configured separately.
