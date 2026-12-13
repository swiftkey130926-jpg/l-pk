# Show VPN

Клиент для публичных серверов VPN Gate (+ свои .ovpn в папке my_servers).

Сборка exe (на Windows, нужен Python 3.10+): запустить `build.bat` -> `dist\ShowVPN.exe`.
Или залить папку на GitHub: workflow `.github/workflows/build.yml` соберёт exe (раздел Artifacts).

Нужен установленный OpenVPN Community. Запуск от администратора (exe запросит сам).

При старте приложение скачивает список, проверяет доступность серверов с вашего ПК
и оставляет до 100 живых (константа KEEP в servers.py).
