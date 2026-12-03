# Azure deployment (template, not verified here)

`main.bicep` sketches Container Apps (API internal, UI external), PostgreSQL Flexible Server,
a user-assigned managed identity, and a Container Apps environment.

Not done in this project:
- No `az bicep build` or what-if run, no deployment, no Key Vault wiring, no private networking.
- The API key secrets (`AUTH_KEYS`) must come from Key Vault references, not plain env values.
- Live Azure OpenAI is not used. Tools here are fixture-backed.

Before production: add Key Vault, private endpoints, revoke UPDATE/DELETE on `audit_events`,
a shared rate limiter, and retention rules for tool results.
