@echo off
rem Сборка VPNHub.exe (Windows, Python 3.10+). Вшивает установщик OpenVPN.
python -m pip install -r requirements.txt || exit /b 1
if not exist payload mkdir payload
powershell -Command "Invoke-WebRequest 'https://swupdate.openvpn.org/community/releases/OpenVPN-2.6.22-I001-amd64.msi' -OutFile payload\openvpn.msi" || exit /b 1
python -m PyInstaller --noconfirm --onefile --windowed --uac-admin --name ShowVPN --icon icon.ico --add-data "payload\openvpn.msi;payload" app.py || exit /b 1
echo Готово: dist\ShowVPN.exe
