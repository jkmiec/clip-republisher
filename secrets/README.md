# secrets/

Put `dailymotion.json` here (chmod 600), or point `DM_SECRETS` at it. It is git-ignored and must never be committed.

```json
{"api_key": "...", "api_secret": "...", "username": "...", "password": "..."}
```
Optional keys: `channel_id`, `refresh_token`.
