"""Запуск и остановка OpenVPN."""
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from servers import APP_DIR, base_dir

NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW
CONNECT_TIMEOUT_MS = 45_000


def bundled_msi():
    """Установщик OpenVPN, вшитый в exe (папка payload)."""
    p = Path(getattr(sys, "_MEIPASS", base_dir())) / "payload" / "openvpn.msi"
    return str(p) if p.is_file() else None


def install_openvpn(msi: str) -> bool:
    """Тихая установка OpenVPN (с драйверами) из вшитого MSI. Нужны права администратора."""
    try:
        r = subprocess.run(["msiexec", "/i", msi, "/qn", "/norestart"],
                           creationflags=NO_WINDOW, timeout=600)
        return r.returncode in (0, 3010)
    except Exception:
        return False


def find_openvpn():
    candidates = [
        base_dir() / "openvpn" / "bin" / "openvpn.exe",
        shutil.which("openvpn"),
    ]
    for env in ("ProgramFiles", "ProgramFiles(x86)"):
        root = os.environ.get(env)
        if root:
            candidates.append(os.path.join(root, "OpenVPN", "bin", "openvpn.exe"))
    for c in candidates:
        if c and os.path.isfile(str(c)):
            return str(c)
    return None


def openvpn_version(exe: str):
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True,
                             timeout=10, creationflags=NO_WINDOW).stdout
        m = re.search(r"OpenVPN (\d+)\.(\d+)", out)
        if m:
            return int(m.group(1)), int(m.group(2))
    except Exception:
        pass
    return (2, 5)


def prepare_config(cfg: str, version) -> str:
    """VPN Gate использует AES-128-CBC; новые версии OpenVPN требуют разрешить его явно."""
    extra = []
    if version >= (2, 5):
        extra.append("data-ciphers AES-256-GCM:AES-128-GCM:AES-128-CBC:AES-256-CBC")
    else:
        extra.append("ncp-ciphers AES-256-GCM:AES-128-GCM:AES-128-CBC:AES-256-CBC")
    return cfg.rstrip() + "\n" + "\n".join(extra) + "\n"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Tunnel(QObject):
    log = pyqtSignal(str)
    # connecting | connected | disconnected | failed | no_openvpn
    state = pyqtSignal(str)
    _line = pyqtSignal(str)
    _exited = pyqtSignal(int)
    _installed = pyqtSignal(bool, str)

    def __init__(self):
        super().__init__()
        self.proc = None
        self.port = 0
        self.connected = False
        self.stopping = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._timeout)
        self._line.connect(self._on_line)
        self._exited.connect(self._on_exit)
        self._installed.connect(self._after_install)
        self.installing = False

    @property
    def active(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, config_text: str):
        if self.active or self.installing:
            return
        exe = find_openvpn()
        if not exe:
            msi = bundled_msi()
            if not msi:
                self.state.emit("no_openvpn")
                return
            self.installing = True
            self.state.emit("installing")
            self.log.emit("Первый запуск: устанавливаю компонент OpenVPN…")
            threading.Thread(target=lambda: self._installed.emit(install_openvpn(msi), config_text),
                             daemon=True).start()
            return
        APP_DIR.mkdir(parents=True, exist_ok=True)
        cfg_path = APP_DIR / "current.ovpn"
        cfg_path.write_text(prepare_config(config_text, openvpn_version(exe)), encoding="utf-8")
        self.port = free_port()
        args = [exe, "--config", str(cfg_path), "--verb", "3",
                "--management", "127.0.0.1", str(self.port)]
        self.connected = False
        self.stopping = False
        try:
            self.proc = subprocess.Popen(
                args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                encoding="utf-8", errors="replace", creationflags=NO_WINDOW, cwd=str(APP_DIR))
        except OSError as e:
            self.log.emit(f"Не удалось запустить OpenVPN: {e}")
            self.state.emit("failed")
            return
        self.state.emit("connecting")
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()
        self.timer.start(CONNECT_TIMEOUT_MS)

    def _after_install(self, ok: bool, config_text: str):
        self.installing = False
        if ok and find_openvpn():
            self.log.emit("Компонент установлен.")
            self.start(config_text)
        else:
            self.state.emit("install_failed")

    def _read(self, proc):
        for line in proc.stdout:
            self._line.emit(line.rstrip())
        self._exited.emit(proc.wait())

    def _on_line(self, line: str):
        self.log.emit(line)
        if "Initialization Sequence Completed" in line and not self.connected:
            self.connected = True
            self.timer.stop()
            self.state.emit("connected")

    def _on_exit(self, code: int):
        self.timer.stop()
        was_ok = self.connected or self.stopping
        self.connected = False
        self.stopping = False
        self.proc = None
        self.state.emit("disconnected" if was_ok else "failed")

    def _timeout(self):
        if self.active and not self.connected:
            self.log.emit("Таймаут подключения, останавливаю.")
            self.stop()

    def _graceful(self):
        """Просим OpenVPN завершиться сам, чтобы он убрал маршруты и DNS."""
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=2) as s:
                s.sendall(b"signal SIGTERM\n")
            return True
        except OSError:
            return False

    def stop(self, wait: bool = False):
        if not self.active:
            return
        self.stopping = True
        proc = self.proc
        if not self._graceful():
            proc.terminate()
        if wait:
            try:
                proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                proc.kill()
        else:
            QTimer.singleShot(6000, lambda: proc.poll() is None and proc.kill())
