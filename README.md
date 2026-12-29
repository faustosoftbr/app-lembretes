# Lembretes do Dia

Aplicativo desktop multiplataforma (**Linux** e **Windows**) que exibe uma checklist diária de lembretes nos horários e dias da semana configurados, com bloqueio até a conclusão ou adiamento (`+15 min` / `+30 min`).

## Estrutura do Projeto

- `storage.py`: Camada de persistência compartilhada (`~/.config/app-lembretes/tasks.json` no Linux e `%APPDATA%\app-lembretes\tasks.json` no Windows).
- `scheduler_core.py`: Lógica compartilhada de agendamento por horário, dia da semana, adiamento (*snooze*) e retorno da suspensão.
- `for-linux/`: Versão **Linux / XFCE** em **GTK 3** + D-Bus (`PrepareForSleep`). Veja [for-linux/README.md](for-linux/README.md).
- `for-windows/`: Versão **Windows** em **Tkinter** (sem dependências externas) + instalador de inicialização automática. Veja [for-windows/README.md](for-windows/README.md).
- `test_lembretes.py`: Testes automatizados.

## Testes

```bash
python3 -m unittest test_lembretes.py -v
```
