# App Lembretes — Versão Windows (`for-windows`)

Interface nativa em **Tkinter** (já incluída no Python oficial para Windows, sem precisar instalar pacotes externos).

## Como executar

1. Instale o **Python 3.10+** (marque a opção *Add Python to PATH* no instalador).
2. Para abrir o aplicativo manualmente:
   ```bat
   python for-windows\lembretes.py --manage
   ```
   *(Ou use `pythonw for-windows\lembretes.py --manage` para abrir sem janela de console.)*

## Configurar abertura automática e horários programados

Execute uma vez o script [install_autostart.bat](file:///home/fausto/Documentos/App%20Lembretes/for-windows/install_autostart.bat) (duplo clique). Ele:
- Cria os atalhos na pasta **Inicializar** (`Startup`) do Windows para o agendador `scheduler.py` e para o verificador de boot `--on-boot`.
- Inicia o agendador imediatamente em segundo plano (sem janela de terminal).

Os dados ficam salvos em `%APPDATA%\app-lembretes\tasks.json`.
