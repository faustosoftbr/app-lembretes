# App Lembretes — Versão Linux / XFCE (`for-linux`)

Interface nativa em **GTK 3** (`PyGObject`) com integração `systemd-logind` via D-Bus (`PrepareForSleep`) para retorno da suspensão.

## Como executar

```bash
# Abrir checklist do dia
python3 for-linux/lembretes.py

# Abrir direto em Gerenciar Lembretes
python3 for-linux/lembretes.py --manage
```

Os dados ficam salvos em `~/.config/app-lembretes/tasks.json`.
