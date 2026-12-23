# Lembretes do Dia

Aplicativo desktop em Python + GTK 3 (XFCE/Linux) que exibe uma checklist diária de lembretes nos horários e dias da semana configurados.

## Arquitetura

- `storage.py`: Camada de persistência atômica em `~/.config/app-lembretes/tasks.json` com validação de entrada ([`TaskStore`](file:///home/fausto/Documentos/App%20Lembretes/storage.py)).
- `scheduler.py`: Daemon em segundo plano que monitora horários programados, adiamentos (*snooze*) e retorno da suspensão via D-Bus (`PrepareForSleep`), emitindo logs estruturados em JSON na `stdout` e tratando `SIGTERM`/`SIGINT`.
- `lembretes.py`: Interface GTK 3 de instância única ([`LembretesApplication`](file:///home/fausto/Documentos/App%20Lembretes/lembretes.py)) com bloqueio de fechamento/minimização até a conclusão da checklist ou adiamento (`+15 min` / `+30 min`).
- `test_lembretes.py`: Testes automatizados de persistência, agendador e interface.

## Execução

```bash
# Abrir checklist do dia
python3 lembretes.py

# Abrir direto em Gerenciar Lembretes
python3 lembretes.py --manage

# Executar suíte de testes
python3 -m unittest test_lembretes.py -v
```
