import sys
import json
import subprocess
import threading
import time
import os

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QPushButton,
    QTextEdit, QLabel, QSystemTrayIcon, QMenu, QAction, QStyle
)
from PyQt5.QtGui import QIcon
import requests


class Launcher(QWidget):
    log_signal = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.flask_process = None
        self._reader_thread = None
        self._stop_reader = threading.Event()

        self.load_config()
        self.init_ui()
        self.create_tray_icon()

        # Connect signal to GUI slot
        self.log_signal.connect(self.append_log)

        # Auto check server status
        self.timer = QTimer()
        self.timer.timeout.connect(self.check_flask_status)
        self.timer.start(2000)  # every 2 seconds

    def load_config(self):
        cfg_path = "config.json"
        if not os.path.exists(cfg_path):
            raise FileNotFoundError("Không tìm thấy config.json")
        with open(cfg_path, "r", encoding="utf-8") as f:
            self.cfg = json.load(f)
        self.url = f"http://{self.cfg.get('host','127.0.0.1')}:{self.cfg.get('port',5000)}"
        self.icon_path = self.cfg.get("icon", "")

    def init_ui(self):
        self.setWindowTitle("Flask Launcher")
        self.resize(600, 480)

        layout = QVBoxLayout()

        self.label = QLabel(f"Flask file: {self.cfg['flask_file']}")
        layout.addWidget(self.label)

        self.btn_start = QPushButton("Start Flask")
        self.btn_start.clicked.connect(self.start_flask)
        layout.addWidget(self.btn_start)

        self.btn_stop = QPushButton("Stop Flask")
        self.btn_stop.clicked.connect(self.stop_flask)
        self.btn_stop.setEnabled(False)
        layout.addWidget(self.btn_stop)

        self.btn_restart = QPushButton("Restart Flask")
        self.btn_restart.clicked.connect(self.restart_flask)
        self.btn_restart.setEnabled(False)
        layout.addWidget(self.btn_restart)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log)

        self.setLayout(layout)

    def create_tray_icon(self):
        # load icon (fallback to standard icon when missing)
        icon = QIcon(self.icon_path) if self.icon_path and os.path.exists(self.icon_path) else None
        if icon is None or icon.isNull():
            icon = self.style().standardIcon(QStyle.SP_ComputerIcon)

        self.tray_icon = QSystemTrayIcon(icon, self)
        self.tray_icon.setToolTip("Flask Launcher")

        tray_menu = QMenu()

        show_action = QAction("Show", self)
        show_action.triggered.connect(self.show_normal)
        tray_menu.addAction(show_action)

        start_action = QAction("Start Flask", self)
        start_action.triggered.connect(self.start_flask)
        tray_menu.addAction(start_action)

        stop_action = QAction("Stop Flask", self)
        stop_action.triggered.connect(self.stop_flask)
        tray_menu.addAction(stop_action)

        exit_action = QAction("Exit", self)
        exit_action.triggered.connect(self.exit_app)
        tray_menu.addAction(exit_action)

        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self.on_tray_activated)
        self.tray_icon.show()

    def on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.show_normal()

    def show_normal(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        # minimize to tray instead of closing
        event.ignore()
        self.hide()
        self.tray_icon.showMessage(
            "Flask Launcher",
            "Ứng dụng đang chạy ngầm. Mở lại từ khay hệ thống.",
            QSystemTrayIcon.Information,
            2000
        )

    def append_log(self, text):
        # runs in main thread
        self.log.append(text)

    def check_flask_status(self):
        try:
            r = requests.get(self.url, timeout=0.6)
            running = r.status_code == 200 or r.status_code == 404 or r.status_code == 500
        except Exception:
            running = False
        self.set_running_ui(running)

    def set_running_ui(self, running: bool):
        self.btn_start.setEnabled(not running)
        self.btn_stop.setEnabled(running)
        self.btn_restart.setEnabled(running)

    def start_flask(self):
        if self.flask_process is not None:
            self.log_signal.emit("Flask đã chạy rồi.")
            return

        python_path = self.cfg.get("venv_python") or sys.executable
        flask_file = self.cfg["flask_file"]

        if not os.path.exists(python_path):
            self.log_signal.emit(f"Không tìm thấy Python ở: {python_path}")
            return
        if not os.path.exists(flask_file):
            self.log_signal.emit(f"Không tìm thấy file Flask: {flask_file}")
            return

        cmd = [python_path, flask_file]

        try:
            self.flask_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                cwd=os.path.dirname(os.path.abspath(flask_file)) or None
            )
        except Exception as e:
            self.log_signal.emit(f"Lỗi khi khởi động Flask: {e}")
            self.flask_process = None
            return

        self._stop_reader.clear()
        self._reader_thread = threading.Thread(target=self._read_output_thread, daemon=True)
        self._reader_thread.start()

        self.log_signal.emit(f"🚀 Flask started with: {python_path}")
        self.set_running_ui(True)

    def _read_output_thread(self):
        """Đọc stdout của process và emit logs về main thread"""
        try:
            if self.flask_process.stdout is None:
                return
            for line in self.flask_process.stdout:
                if self._stop_reader.is_set():
                    break
                text = line.rstrip()
                self.log_signal.emit(text)
        except Exception as e:
            # thread-safe reporting
            self.log_signal.emit(f"Reader thread error: {e}")

    def stop_flask(self):
        if not self.flask_process:
            self.log_signal.emit("Flask chưa chạy.")
            return

        self.log_signal.emit("⛔ Đang dừng Flask...")
        try:
            # Ask process to terminate gently
            self.flask_process.terminate()
            try:
                self.flask_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.log_signal.emit("Flask không phản hồi, kill process...")
                self.flask_process.kill()
                self.flask_process.wait(timeout=3)
        except Exception as e:
            self.log_signal.emit(f"Lỗi khi dừng Flask: {e}")

        # stop reader thread
        self._stop_reader.set()
        self._reader_thread = None
        self.flask_process = None

        self.set_running_ui(False)
        self.log_signal.emit("Flask đã dừng.")

    def restart_flask(self):
        self.log_signal.emit("🔄 Restart Flask...")
        self.stop_flask()
        # small delay to ensure port freed
        time.sleep(1)
        self.start_flask()

    def exit_app(self):
        # stop flask and quit
        try:
            self.stop_flask()
        except Exception:
            pass
        self.tray_icon.hide()
        QApplication.quit()


def main():
    # Important: requests may not be installed in system python; ensure venv exists and has libs
    app = QApplication(sys.argv)
    w = Launcher()
    w.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
