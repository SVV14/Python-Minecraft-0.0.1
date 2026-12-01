import minecraft_launcher_lib
import customtkinter as ctk
import subprocess
import threading
import os
import sys
import json
import zipfile
import webbrowser
import requests
import http.server
import urllib.parse
import queue
import glob
import shutil
from tkinter import messagebox, filedialog

# --- Константы ---
MODRINTH_API = "https://api.modrinth.com/v2"
HEADERS = {"User-Agent": "PythonLauncher/4.0 (open-source)"}

AZURE_CLIENT_ID = ""
AZURE_REDIRECT_URL = "http://localhost:8080/callback"

CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "launcher_config.json")

C = {
    "bg": "#0f0f10", "card": "#1a1a1d", "card_alt": "#242428",
    "accent": "#4ade80", "accent_hover": "#22c55e",
    "text": "#f3f4f6", "text_dim": "#9ca3af",
    "danger": "#ef4444", "warning": "#fbbf24", "info": "#3b82f6",
    "success": "#4ade80",
}

FONT_TITLE = ("Ubuntu", 20, "bold")
FONT_H2 = ("Ubuntu", 14, "bold")
FONT_BODY = ("Ubuntu", 12)
FONT_BOLD = ("Ubuntu", 12, "bold")
FONT_SMALL = ("Ubuntu", 10)

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("green")


# ==========================================================
# ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# ==========================================================
def load_config():
    default = {"memory_mb": 2048, "java_path": "", "last_version": ""}
    if os.path.isfile(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, encoding="utf-8") as f:
                data = json.load(f)
            for k, v in default.items():
                data.setdefault(k, v)
            return data
        except Exception:
            pass
    return default


def save_config(cfg):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def get_system_ram_mb():
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) // 1024
    except Exception:
        pass
    return 8192


def detect_java():
    paths = set()
    which_java = shutil.which("java")
    if which_java:
        paths.add(which_java)
    for pattern in ["/usr/lib/jvm/*/bin/java", "/usr/local/bin/java", "/opt/*/bin/java"]:
        paths.update(glob.glob(pattern))
    return sorted(paths)


# ==========================================================
# ДИАЛОГ ВЫБОРА ВЕРСИИ
# ==========================================================
class VersionPicker(ctk.CTkToplevel):
    def __init__(self, master, version_data, on_select, current_display=None):
        super().__init__(master)
        self.title("📦 Выбор версии")
        self.geometry("640x740")
        self.configure(fg_color=C["bg"])
        self.transient(master)
        self.grab_set()

        self.version_data = version_data  # {display: {kind, id, type}}
        self.on_select = on_select
        self.current_display = current_display

        self.search_var = ctk.StringVar()
        self.filter_var = ctk.StringVar(value="all")

        header = ctk.CTkFrame(self, fg_color=C["card"])
        header.pack(fill="x", padx=10, pady=(10, 5))
        ctk.CTkLabel(header, text="📦 Выбор версии", font=FONT_H2,
                     text_color=C["accent"]).pack(padx=15, pady=10, side="left")
        ctk.CTkLabel(header, text=f"Всего: {len(version_data)}",
                     font=FONT_SMALL, text_color=C["text_dim"]).pack(padx=15, pady=10, side="right")

        search_frame = ctk.CTkFrame(self, fg_color="transparent")
        search_frame.pack(fill="x", padx=10, pady=5)
        ctk.CTkEntry(search_frame, textvariable=self.search_var,
                     placeholder_text="🔍 Поиск по названию...",
                     fg_color=C["card"]).pack(fill="x")
        self.search_var.trace_add("write", lambda *a: self.refresh())

        filter_frame = ctk.CTkFrame(self, fg_color="transparent")
        filter_frame.pack(fill="x", padx=10, pady=5)
        for label, value in [("Все", "all"), ("🟢 Релизы", "release"),
                              ("🟡 Снапшоты", "snapshot"), ("🟠 Беты", "beta"),
                              ("🔴 Альфы", "alpha"), ("📦 Инстансы", "instance")]:
            ctk.CTkRadioButton(filter_frame, text=label,
                                variable=self.filter_var, value=value,
                                command=self.refresh, fg_color=C["accent"],
                                font=FONT_SMALL).pack(side="left", padx=3)

        self.list_frame = ctk.CTkScrollableFrame(self, fg_color=C["card"])
        self.list_frame.pack(fill="both", expand=True, padx=10, pady=10)

        self.refresh()

    def refresh(self):
        for w in self.list_frame.winfo_children():
            w.destroy()

        q = self.search_var.get().strip().lower()
        filt = self.filter_var.get()

        filtered = []
        for display, info in self.version_data.items():
            if filt != "all" and info["type"] != filt:
                continue
            if q and q not in display.lower() and q not in info["id"].lower():
                continue
            filtered.append((display, info))

        if not filtered:
            ctk.CTkLabel(self.list_frame, text="Ничего не найдено",
                          text_color=C["text_dim"]).pack(pady=30)
            return

        for display, info in filtered:
            is_current = (display == self.current_display)
            btn_color = C["accent"] if is_current else C["card_alt"]
            txt_color = "#000" if is_current else C["text"]
            ctk.CTkButton(
                self.list_frame, text=display, anchor="w",
                height=34, font=FONT_BODY,
                fg_color=btn_color, hover_color=C["accent_hover"],
                text_color=txt_color,
                command=lambda d=display: self.pick(d),
            ).pack(fill="x", pady=1, padx=2)

    def pick(self, display):
        info = self.version_data[display]
        self.on_select(display, info["kind"], info["id"])
        self.destroy()


# ==========================================================
# ОСНОВНОЕ ОКНО
# ==========================================================
class MinecraftLauncher(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("🐍 Python Minecraft Launcher v4.0")
        self.geometry("680x860")
        self.minsize(600, 740)
        self.configure(fg_color=C["bg"])

        # Директории
        self.minecraft_dir = minecraft_launcher_lib.utils.get_minecraft_directory()
        self.instances_dir = os.path.join(self.minecraft_dir, "instances")
        self.tmp_dir = os.path.expanduser("~/tmp")
        os.makedirs(self.instances_dir, exist_ok=True)
        os.makedirs(self.tmp_dir, exist_ok=True)

        # Состояние
        self.config = load_config()
        self.login_data = None
        self.version_map = {}
        self.current_version_display = None
        self.console_win = None
        self.proc_running = False

        # Заголовок
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=20, pady=(15, 5))
        ctk.CTkLabel(header, text="🐍 Python Minecraft Launcher",
                     font=FONT_TITLE, text_color=C["accent"]).pack(side="left")
        ctk.CTkLabel(header, text="v4.0", font=FONT_SMALL,
                     text_color=C["text_dim"]).pack(side="left", padx=8, pady=(8, 0))

        # Вкладки
        self.tabview = ctk.CTkTabview(
            self, fg_color=C["card"],
            segmented_button_selected_color=C["accent"],
            segmented_button_selected_hover_color=C["accent_hover"],
        )
        self.tabview.pack(pady=5, padx=20, fill="both", expand=True)
        self.tabview.add("🎮 Играть")
        self.tabview.add("🛒 Маркетплейс")
        self.tabview.add("⚙️ Настройки")

        self.setup_play_tab()
        self.setup_marketplace_tab()
        self.setup_settings_tab()

        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def on_close(self):
        self.config["memory_mb"] = self._get_memory_value()
        save_config(self.config)
        self.destroy()

    # ==================================================
    # ИГРАТЬ
    # ==================================================
    def setup_play_tab(self):
        tab = self.tabview.tab("🎮 Играть")

        # --- Аккаунт ---
        acc = ctk.CTkFrame(tab, fg_color=C["card_alt"])
        acc.pack(pady=(10, 8), padx=5, fill="x")
        ctk.CTkLabel(acc, text="👤 Аккаунт", font=FONT_H2,
                     text_color=C["text"]).pack(pady=(10, 5), padx=15, anchor="w")

        self.mode_selector = ctk.CTkSegmentedButton(
            acc, values=["Офлайн", "Microsoft"], command=self.on_mode_change,
            selected_color=C["accent"], selected_hover_color=C["accent_hover"],
        )
        self.mode_selector.pack(pady=5, padx=15, fill="x")
        self.mode_selector.set("Офлайн")

        self.entry_username = ctk.CTkEntry(acc, placeholder_text="Никнейм", fg_color=C["card"])
        self.entry_username.pack(pady=5, padx=15, fill="x")
        self.entry_username.insert(0, "Player")

        self.btn_login = ctk.CTkButton(acc, text="🔐 Войти через Microsoft",
                                        command=self.start_ms_login,
                                        fg_color=C["info"], hover_color="#2563eb")
        self.btn_login.pack(pady=5, padx=15, fill="x")
        self.btn_login.configure(state="disabled")

        self.label_account_status = ctk.CTkLabel(acc, text="Режим: Офлайн",
                                                  text_color=C["text_dim"], font=FONT_SMALL)
        self.label_account_status.pack(pady=(0, 10), padx=15)

        # --- Версия ---
        ver = ctk.CTkFrame(tab, fg_color=C["card_alt"])
        ver.pack(pady=8, padx=5, fill="x")
        ver_head = ctk.CTkFrame(ver, fg_color="transparent")
        ver_head.pack(fill="x", padx=15, pady=(10, 0))
        ctk.CTkLabel(ver_head, text="📦 Версия / Инстанс", font=FONT_H2,
                     text_color=C["text"]).pack(side="left")
        ctk.CTkButton(ver_head, text="🔄", width=40, command=self.refresh_version_list,
                      fg_color="transparent", hover_color=C["card"],
                      text_color=C["text"]).pack(side="right")

        self.btn_version = ctk.CTkButton(
            ver, text="📦 Загрузка версий...",
            command=self.open_version_picker,
            anchor="w", height=40, font=FONT_BODY,
            fg_color=C["card"], hover_color=C["card_alt"],
            text_color=C["text"],
        )
        self.btn_version.pack(pady=8, padx=15, fill="x")

        self.label_versions_info = ctk.CTkLabel(ver, text="", text_color=C["text_dim"],
                                                 font=FONT_SMALL)
        self.label_versions_info.pack(pady=(0, 10), padx=15)

        # --- Память ---
        mem = ctk.CTkFrame(tab, fg_color=C["card_alt"])
        mem.pack(pady=8, padx=5, fill="x")

        mem_head = ctk.CTkFrame(mem, fg_color="transparent")
        mem_head.pack(fill="x", padx=15, pady=(10, 0))
        ctk.CTkLabel(mem_head, text="💾 Память (МБ)", font=FONT_H2,
                     text_color=C["text"]).pack(side="left")
        sys_ram = get_system_ram_mb()
        ctk.CTkLabel(mem_head, text=f"ОЗУ: {sys_ram} МБ",
                     font=FONT_SMALL, text_color=C["text_dim"]).pack(side="right")

        mem_row = ctk.CTkFrame(mem, fg_color="transparent")
        mem_row.pack(pady=5, padx=15, fill="x")
        self.entry_memory = ctk.CTkEntry(mem_row, width=100, fg_color=C["card"])
        self.entry_memory.pack(side="left", fill="x", expand=True)
        self.entry_memory.insert(0, str(self.config.get("memory_mb", 2048)))

        max_preset = max(1024, min(16384, (sys_ram // 1024) * 1024))
        for preset in ["1024", "2048", "4096", str(max_preset)]:
            ctk.CTkButton(mem_row, text=preset, width=55, fg_color=C["card"],
                          hover_color=C["accent_hover"], font=FONT_SMALL,
                          command=lambda p=preset: self._set_memory(p)).pack(side="left", padx=3)
        ctk.CTkLabel(mem, text="", height=8).pack()

        # --- Прогресс ---
        self.progress = ctk.CTkProgressBar(tab, mode="indeterminate",
                                            progress_color=C["accent"])
        self.progress.pack(fill="x", padx=5, pady=(5, 0))
        self.progress.set(0)

        # --- Кнопка запуска и консоль ---
        btn_row = ctk.CTkFrame(tab, fg_color="transparent")
        btn_row.pack(pady=(10, 5), padx=5, fill="x")

        self.btn_launch = ctk.CTkButton(
            btn_row, text="▶  ЗАПУСТИТЬ MINECRAFT",
            command=self.start_launch_thread,
            height=50, font=("Ubuntu", 16, "bold"),
            fg_color=C["accent"], hover_color=C["accent_hover"],
            text_color="#000",
        )
        self.btn_launch.pack(side="left", fill="x", expand=True)

        ctk.CTkButton(btn_row, text="📜", width=50, height=50,
                      command=self.show_console,
                      fg_color=C["card_alt"], hover_color=C["card"],
                      text_color=C["text"]).pack(side="left", padx=(5, 0))

        self.label_status = ctk.CTkLabel(tab, text="Готов к запуску",
                                          text_color=C["text_dim"], font=FONT_BODY)
        self.label_status.pack(pady=(0, 10), padx=5)

        threading.Thread(target=self.refresh_version_list, daemon=True).start()

    def _set_memory(self, value):
        self.entry_memory.delete(0, "end")
        self.entry_memory.insert(0, value)

    def _get_memory_value(self):
        try:
            return int(self.entry_memory.get())
        except Exception:
            return 2048

    def open_version_picker(self):
        if not self.version_map:
            messagebox.showinfo("Подождите", "Список версий ещё загружается.")
            return
        VersionPicker(self, self.version_map, self._on_version_selected,
                      self.current_version_display)

    def _on_version_selected(self, display, kind, ident):
        self.current_version_display = display
        self.btn_version.configure(text=f"📦 {display}")
        self.config["last_version"] = display
        save_config(self.config)

    def on_mode_change(self, value):
        if value == "Microsoft":
            if not AZURE_CLIENT_ID:
                messagebox.showwarning(
                    "Azure не настроен",
                    "Для входа через Microsoft задайте AZURE_CLIENT_ID в начале launcher.py.\n\n"
                    "Инструкция: https://minecraft-launcher-lib.readthedocs.io/en/latest/tutorial/microsoft_login.html",
                )
                self.mode_selector.set("Офлайн")
                return
            self.entry_username.configure(state="disabled")
            self.btn_login.configure(state="normal")
            self.label_account_status.configure(text="Режим: Microsoft", text_color=C["warning"])
        else:
            self.entry_username.configure(state="normal")
            self.btn_login.configure(state="disabled")
            self.login_data = None
            self.label_account_status.configure(text="Режим: Офлайн", text_color=C["text_dim"])

    # ---------- Microsoft ----------
    def start_ms_login(self):
        self.btn_login.configure(state="disabled", text="⏳ Ожидание входа...")
        self.label_account_status.configure(text="Открываю браузер...", text_color=C["warning"])
        threading.Thread(target=self._do_ms_login, daemon=True).start()

    def _do_ms_login(self):
        try:
            login_url, _, code_verifier = minecraft_launcher_lib.microsoft_account.get_secure_login_data(
                AZURE_CLIENT_ID, AZURE_REDIRECT_URL
            )
            port = urllib.parse.urlparse(AZURE_REDIRECT_URL).port or 8080
            result_queue = queue.Queue()

            class Handler(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                    if "code" in params:
                        result_queue.put(("code", params["code"][0]))
                    else:
                        result_queue.put(("error", params.get("error_description", ["unknown"])[0]))
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(
                        "<html><body style='background:#1a1a1d;color:#4ade80;"
                        "font-family:sans-serif;text-align:center;padding:50px'>"
                        "<h1>✅ Вход выполнен!</h1>"
                        "<p>Закройте это окно и вернитесь в лаунчер.</p>"
                        "</body></html>".encode("utf-8"))

                def log_message(self, *a):
                    pass

            try:
                server = http.server.HTTPServer(("localhost", port), Handler)
            except OSError as e:
                raise RuntimeError(f"Порт {port} занят: {e}")

            threading.Thread(target=lambda: server.handle_request(), daemon=True).start()
            webbrowser.open(login_url)

            try:
                kind, value = result_queue.get(timeout=180)
            except queue.Empty:
                raise RuntimeError("Таймаут (3 минуты)")
            finally:
                server.server_close()

            if kind == "error":
                raise RuntimeError(f"Ошибка авторизации: {value}")

            auth_data = minecraft_launcher_lib.microsoft_account.complete_login(
                AZURE_CLIENT_ID, None, AZURE_REDIRECT_URL, value, code_verifier
            )
            self.login_data = {
                "name": auth_data["name"],
                "id": auth_data["id"],
                "access_token": auth_data["access_token"],
            }
            self.after(0, self._on_login_success)
        except Exception as e:
            err = str(e)[:80]
            self.after(0, lambda: self.label_account_status.configure(
                text=f"❌ {err}", text_color=C["danger"]))
            self.after(0, lambda: self.btn_login.configure(
                state="normal", text="🔐 Войти через Microsoft"))

    def _on_login_success(self):
        self.label_account_status.configure(
            text=f"✅ Вошли как {self.login_data['name']}", text_color=C["accent"])
        self.btn_login.configure(state="disabled", text="✅ Вход выполнен")

    # ---------- Версии ----------
    def refresh_version_list(self):
        try:
            self.after(0, lambda: self.label_versions_info.configure(text="Загрузка версий..."))
            versions = minecraft_launcher_lib.utils.get_version_list()
            type_icon = {"release": "🟢", "snapshot": "🟡", "beta": "🟠", "alpha": "🔴"}
            versions_sorted = sorted(versions, key=lambda v: v.get("releaseTime", ""), reverse=True)

            self.version_map = {}
            values = []

            if os.path.isdir(self.instances_dir):
                for name in sorted(os.listdir(self.instances_dir)):
                    meta_file = os.path.join(self.instances_dir, name, "instance.json")
                    if os.path.isfile(meta_file):
                        display = f"📦 {name}"
                        self.version_map[display] = {"kind": "instance", "id": name, "type": "instance"}
                        values.append(display)

            for v in versions_sorted:
                icon = type_icon.get(v["type"], "⚪")
                display = f"{icon} {v['id']}"
                self.version_map[display] = {"kind": "vanilla", "id": v["id"], "type": v["type"]}
                values.append(display)

            def update_ui():
                count_v = len(versions)
                count_i = len(values) - count_v
                self.label_versions_info.configure(
                    text=f"Версий: {count_v} · Инстансов: {count_i}")

                if self.current_version_display in self.version_map:
                    self.btn_version.configure(text=f"📦 {self.current_version_display}")
                else:
                    for v in versions_sorted:
                        if v["type"] == "release":
                            display = f"🟢 {v['id']}"
                            self.current_version_display = display
                            self.btn_version.configure(text=f"📦 {display}")
                            break
                    else:
                        if values:
                            self.current_version_display = values[0]
                            self.btn_version.configure(text=f"📦 {values[0]}")

            self.after(0, update_ui)
        except Exception as e:
            self.after(0, lambda: messagebox.showerror("Ошибка", f"Не удалось загрузить версии: {e}"))

    # ---------- Запуск ----------
    def start_launch_thread(self):
        if self.proc_running:
            return
        if not self.current_version_display:
            messagebox.showwarning("Версия", "Сначала выберите версию.")
            return
        if self.current_version_display not in self.version_map:
            messagebox.showerror("Ошибка", "Выбранная версия больше не доступна. Обновите список.")
            return

        self.btn_launch.configure(state="disabled", text="⏳ Подготовка...")
        self.progress.start()
        self.label_status.configure(text="Подготовка...", text_color=C["warning"])
        threading.Thread(target=self.launch_game, daemon=True).start()

    def launch_game(self):
        try:
            display = self.current_version_display
            info = self.version_map[display]
            memory_mb = self._get_memory_value()

            if info["kind"] == "vanilla":
                version_id = info["id"]
                game_dir = self.minecraft_dir
                self.update_status(f"Установка {version_id}...", C["warning"])

                def cb_set_status(s):
                    self.update_status(s, C["warning"])

                minecraft_launcher_lib.install.install_minecraft_version(
                    version_id, self.minecraft_dir,
                    callback={"setStatus": cb_set_status},
                )
            else:
                instance_path = os.path.join(self.instances_dir, info["id"])
                meta_file = os.path.join(instance_path, "instance.json")
                with open(meta_file, encoding="utf-8") as f:
                    meta = json.load(f)
                version_id = meta.get("version_id")
                game_dir = instance_path

                if not version_id or not os.path.isdir(os.path.join(self.minecraft_dir, "versions", version_id)):
                    self.update_status(f"Восстановление {info['id']}...", C["warning"])
                    self.install_loader_for_meta(meta)
                    with open(meta_file, "w", encoding="utf-8") as f:
                        json.dump(meta, f, ensure_ascii=False, indent=2)
                    version_id = meta["version_id"]

            options = {
                "jvmArguments": [f"-Xmx{memory_mb}M", f"-Xms{min(memory_mb, 1024)}M"],
                "gameDirectory": game_dir,
                "launcherName": "PythonLauncher",
                "launcherVersion": "4.0",
            }

            if self.config.get("java_path"):
                options["executablePath"] = self.config["java_path"]

            if self.mode_selector.get() == "Microsoft":
                if not self.login_data:
                    self.show_error("Сначала войдите через Microsoft.")
                    self._finish_launch()
                    return
                options.update({
                    "username": self.login_data["name"],
                    "uuid": self.login_data["id"],
                    "token": self.login_data["access_token"],
                })
            else:
                username = self.entry_username.get().strip()
                if not username:
                    self.show_error("Введите никнейм.")
                    self._finish_launch()
                    return
                options.update({"username": username, "uuid": "", "token": ""})

            self.update_status(f"Запуск {version_id}...", C["info"])
            command = minecraft_launcher_lib.command.get_minecraft_command(
                version_id, self.minecraft_dir, options
            )

            self.proc_running = True
            self.after(0, self.show_console)

            proc = subprocess.Popen(
                command, cwd=game_dir,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1,
                encoding="utf-8", errors="replace",
            )

            for line in iter(proc.stdout.readline, ""):
                if line:
                    self.after(0, lambda l=line: self.append_console(l))

            proc.wait()
            self.proc_running = False
            self.update_status("✅ Игра завершилась", C["accent"])
        except Exception as e:
            self.update_status("❌ Ошибка", C["danger"])
            self.show_error(f"Ошибка запуска: {e}")
        finally:
            self._finish_launch()

    def _finish_launch(self):
        def upd():
            self.btn_launch.configure(state="normal", text="▶  ЗАПУСТИТЬ MINECRAFT")
            self.progress.stop()
            self.progress.set(0)
        self.after(0, upd)

    # ---------- Консоль ----------
    def show_console(self):
        if self.console_win and self.console_win.winfo_exists():
            self.console_win.focus()
            return
        self.console_win = ctk.CTkToplevel(self)
        self.console_win.title("📜 Консоль Minecraft")
        self.console_win.geometry("760x520")
        self.console_win.configure(fg_color=C["bg"])
        self.console_text = ctk.CTkTextbox(self.console_win, font=("Courier New", 11),
                                            fg_color=C["card"], text_color=C["text"],
                                            wrap="word")
        self.console_text.pack(fill="both", expand=True, padx=10, pady=10)
        self.console_text.insert("end", "Консоль Minecraft. Здесь будет вывод игры.\n")

    def append_console(self, text):
        if self.console_win and self.console_win.winfo_exists() and hasattr(self, "console_text"):
            self.console_text.insert("end", text)
            self.console_text.see("end")

    # ==================================================
    # МАРКЕТПЛЕЙС
    # ==================================================
    def setup_marketplace_tab(self):
        tab = self.tabview.tab("🛒 Маркетплейс")
        ctk.CTkLabel(tab, text="🛒 Modrinth Marketplace", font=FONT_TITLE,
                     text_color=C["accent"]).pack(pady=(10, 5))
        ctk.CTkLabel(tab, text="Установка модпаков в один клик",
                     text_color=C["text_dim"], font=FONT_SMALL).pack(pady=(0, 10))

        search = ctk.CTkFrame(tab, fg_color=C["card_alt"])
        search.pack(pady=5, padx=5, fill="x")
        self.entry_search = ctk.CTkEntry(search,
                                          placeholder_text="Поиск: fabulously optimized, better mc, ...",
                                          fg_color=C["card"])
        self.entry_search.pack(pady=10, padx=10, fill="x", side="left", expand=True)
        self.entry_search.bind("<Return>", lambda e: self.search_modpacks())
        ctk.CTkButton(search, text="🔍", width=50, command=self.search_modpacks,
                      fg_color=C["accent"], text_color="#000",
                      hover_color=C["accent_hover"]).pack(pady=10, padx=(5, 10), side="right")

        import_row = ctk.CTkFrame(tab, fg_color="transparent")
        import_row.pack(fill="x", padx=5, pady=3)
        ctk.CTkButton(import_row, text="📁 Импорт .mrpack из файла",
                      command=self.import_local_modpack,
                      fg_color=C["card_alt"], hover_color=C["card"]).pack(fill="x")

        self.results_frame = ctk.CTkScrollableFrame(tab, label_text="Результаты",
                                                     fg_color=C["card_alt"])
        self.results_frame.pack(pady=10, padx=5, fill="both", expand=True)

        self.label_market_status = ctk.CTkLabel(tab, text="Введите запрос и нажмите 🔍",
                                                  text_color=C["text_dim"])
        self.label_market_status.pack(pady=(0, 10))

    def search_modpacks(self):
        query = self.entry_search.get().strip()
        if not query:
            return
        self.label_market_status.configure(text="🔍 Поиск...", text_color=C["warning"])
        for w in self.results_frame.winfo_children():
            w.destroy()
        threading.Thread(target=self._do_search, args=(query,), daemon=True).start()

    def _do_search(self, query):
        try:
            r = requests.get(
                f"{MODRINTH_API}/search",
                params={"query": query, "facets": '[["project_type:modpack"]]', "limit": 20},
                headers=HEADERS, timeout=15,
            )
            r.raise_for_status()
            self.after(0, self._render_results, r.json().get("hits", []))
        except Exception as e:
            self.after(0, lambda: self.label_market_status.configure(
                text=f"❌ {e}", text_color=C["danger"]))

    def _render_results(self, hits):
        if not hits:
            self.label_market_status.configure(text="Ничего не найдено", text_color=C["text_dim"])
            return
        for hit in hits:
            title = hit.get("title", hit.get("slug", "?"))
            desc = (hit.get("description") or "")[:90]
            downloads = hit.get("downloads", 0)

            card = ctk.CTkFrame(self.results_frame, fg_color=C["card"], corner_radius=8)
            card.pack(fill="x", pady=3, padx=3)

            top = ctk.CTkFrame(card, fg_color="transparent")
            top.pack(fill="x", padx=10, pady=(8, 2))
            ctk.CTkLabel(top, text=title, font=FONT_BOLD,
                         text_color=C["text"], anchor="w").pack(side="left")
            ctk.CTkLabel(top, text=f"⬇ {downloads:,}", font=FONT_SMALL,
                         text_color=C["text_dim"]).pack(side="right")

            ctk.CTkLabel(card, text=desc, font=FONT_SMALL, text_color=C["text_dim"],
                         wraplength=560, justify="left", anchor="w").pack(fill="x", padx=10)

            ctk.CTkButton(card, text="📥 Установить", height=28,
                          command=lambda h=hit: self.install_modpack(h),
                          fg_color=C["accent"], text_color="#000",
                          hover_color=C["accent_hover"]).pack(pady=(4, 8), padx=10, fill="x")

        self.label_market_status.configure(text=f"✅ Найдено: {len(hits)}", text_color=C["accent"])

    def install_modpack(self, hit):
        slug, title = hit.get("slug"), hit.get("title", hit.get("slug"))
        self.label_market_status.configure(text=f"📥 Установка «{title}»...",
                                             text_color=C["warning"])
        threading.Thread(target=self._do_install_slug, args=(slug, title), daemon=True).start()

    def _do_install_slug(self, slug, title):
        try:
            name = self.install_from_slug(slug, title)
            self.after(0, lambda: self.label_market_status.configure(
                text=f"✅ «{name}» установлен!", text_color=C["accent"]))
            self.after(0, self.refresh_version_list)
        except Exception as e:
            self.after(0, lambda: self.label_market_status.configure(
                text=f"❌ {str(e)[:100]}", text_color=C["danger"]))

    def import_local_modpack(self):
        path = filedialog.askopenfilename(
            title="Выберите .mrpack", filetypes=[("Modrinth Modpack", "*.mrpack")])
        if not path:
            return
        self.label_market_status.configure(text="📥 Импорт из файла...", text_color=C["warning"])
        threading.Thread(target=self._do_import_local, args=(path,), daemon=True).start()

    def _do_import_local(self, path):
        try:
            name = self.install_from_mrpack(path, os.path.basename(path).replace(".mrpack", ""))
            self.after(0, lambda: self.label_market_status.configure(
                text=f"✅ «{name}» установлен!", text_color=C["accent"]))
            self.after(0, self.refresh_version_list)
        except Exception as e:
            self.after(0, lambda: self.label_market_status.configure(
                text=f"❌ {str(e)[:100]}", text_color=C["danger"]))

    def install_from_slug(self, slug, title):
        r = requests.get(f"{MODRINTH_API}/project/{slug}/version",
                          headers=HEADERS, timeout=30)
        r.raise_for_status()
        versions = r.json()
        if not versions:
            raise RuntimeError("Нет версий")
        release = next((v for v in versions if v.get("version_type") == "release"), versions[0])
        files = release.get("files", [])
        if not files:
            raise RuntimeError("Нет файлов")
        primary = next((f for f in files if f.get("primary")), files[0])

        mrpack_path = os.path.join(self.tmp_dir, f"{slug}.mrpack")
        self.update_status(f"Скачивание {slug}.mrpack...", C["warning"])
        with requests.get(primary["url"], headers=HEADERS, stream=True, timeout=180) as resp:
            resp.raise_for_status()
            with open(mrpack_path, "wb") as f:
                for chunk in resp.iter_content(65536):
                    f.write(chunk)

        try:
            return self.install_from_mrpack(mrpack_path, title, remove_after=True)
        finally:
            pass

    def install_from_mrpack(self, mrpack_path, fallback_title, remove_after=False):
        try:
            with zipfile.ZipFile(mrpack_path) as zf:
                if "modrinth.index.json" not in zf.namelist():
                    raise RuntimeError("Неверный .mrpack")
                index = json.loads(zf.read("modrinth.index.json"))
                raw_name = index.get("name") or fallback_title
                safe = "".join(c for c in raw_name if c not in r'\/:*?"<>|').strip() or "modpack"
                inst_path = os.path.join(self.instances_dir, safe)
                os.makedirs(inst_path, exist_ok=True)

                for member in zf.namelist():
                    for prefix in ("overrides/", "client-overrides/"):
                        if member.startswith(prefix) and not member.endswith("/"):
                            target = os.path.join(inst_path, member[len(prefix):])
                            os.makedirs(os.path.dirname(target), exist_ok=True)
                            with zf.open(member) as src, open(target, "wb") as dst:
                                dst.write(src.read())
                            break

            files_list = index.get("files", [])
            total = len(files_list)
            for i, entry in enumerate(files_list):
                if entry.get("env", {}).get("client") == "unsupported":
                    continue
                rel = entry.get("path", "")
                urls = entry.get("downloads", [])
                if not rel or not urls:
                    continue
                target = os.path.join(inst_path, rel)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                self.update_status(f"Файлы {i+1}/{total}...", C["warning"])
                with requests.get(urls[0], headers=HEADERS, stream=True, timeout=180) as resp:
                    resp.raise_for_status()
                    with open(target, "wb") as f:
                        for chunk in resp.iter_content(65536):
                            f.write(chunk)

            deps = index.get("dependencies", {})
            mc_version = deps.get("minecraft")
            if not mc_version:
                raise RuntimeError("Нет версии MC в индексе")

            meta = {"name": safe, "mc_version": mc_version, "deps": deps, "version_id": None}
            self.install_loader_for_meta(meta)

            with open(os.path.join(inst_path, "instance.json"), "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False, indent=2)
            return safe
        finally:
            if remove_after and os.path.isfile(mrpack_path):
                try:
                    os.remove(mrpack_path)
                except Exception:
                    pass

    def install_loader_for_meta(self, meta):
        mc, deps = meta["mc_version"], meta.get("deps", {})
        try:
            if "fabric-loader" in deps:
                vid = minecraft_launcher_lib.fabric.install_fabric(
                    mc, self.minecraft_dir, loader_version=deps["fabric-loader"])
            elif "quilt-loader" in deps:
                vid = minecraft_launcher_lib.quilt.install_quilt(
                    mc, self.minecraft_dir, loader_version=deps["quilt-loader"])
            elif "forge" in deps:
                vid = minecraft_launcher_lib.forge.install_forge_version(
                    f"{mc}-{deps['forge']}", self.minecraft_dir)
            elif "neoforge" in deps:
                try:
                    vid = minecraft_launcher_lib.neoforge.install_neoforge_version(
                        f"{mc}-{deps['neoforge']}", self.minecraft_dir)
                except Exception:
                    vid = minecraft_launcher_lib.neoforge.install_neoforge_version(
                        deps["neoforge"], self.minecraft_dir)
            else:
                vid = minecraft_launcher_lib.install.install_minecraft_version(
                    mc, self.minecraft_dir)
            meta["version_id"] = vid
            return vid
        except Exception as e:
            raise RuntimeError(f"Загрузчик: {e}")

    # ==================================================
    # НАСТРОЙКИ
    # ==================================================
    def setup_settings_tab(self):
        tab = self.tabview.tab("⚙️ Настройки")
        ctk.CTkLabel(tab, text="⚙️ Настройки", font=FONT_TITLE,
                     text_color=C["accent"]).pack(pady=(10, 10))

        scroll = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=0, pady=0)

        # Путь
        path_card = ctk.CTkFrame(scroll, fg_color=C["card_alt"])
        path_card.pack(pady=8, padx=5, fill="x")
        ctk.CTkLabel(path_card, text="📁 Папка .minecraft", font=FONT_H2,
                     text_color=C["text"]).pack(pady=(10, 5), padx=15, anchor="w")
        e = ctk.CTkEntry(path_card, fg_color=C["card"])
        e.pack(pady=5, padx=15, fill="x")
        e.insert(0, self.minecraft_dir)
        e.configure(state="readonly")
        ctk.CTkLabel(path_card, text="", height=8).pack()

        # Java
        java_card = ctk.CTkFrame(scroll, fg_color=C["card_alt"])
        java_card.pack(pady=8, padx=5, fill="x")
        ctk.CTkLabel(java_card, text="☕ Java", font=FONT_H2,
                     text_color=C["text"]).pack(pady=(10, 5), padx=15, anchor="w")
        ctk.CTkLabel(java_card, text="Путь к исполняемому файлу java (оставьте пустым для авто)",
                     font=FONT_SMALL, text_color=C["text_dim"]).pack(padx=15, anchor="w")
        java_row = ctk.CTkFrame(java_card, fg_color="transparent")
        java_row.pack(pady=5, padx=15, fill="x")
        self.entry_java = ctk.CTkEntry(java_row, fg_color=C["card"])
        self.entry_java.pack(side="left", fill="x", expand=True)
        self.entry_java.insert(0, self.config.get("java_path", ""))
        ctk.CTkButton(java_row, text="📂", width=40,
                      command=self.browse_java,
                      fg_color=C["card"], hover_color=C["card_alt"]).pack(side="left", padx=(3, 0))
        ctk.CTkButton(java_card, text="🔍 Найти установленные Java",
                      command=self.detect_and_show_java,
                      fg_color=C["card"], hover_color=C["card_alt"]).pack(pady=(5, 10), padx=15, fill="x")

        # Скин
        skin_card = ctk.CTkFrame(scroll, fg_color=C["card_alt"])
        skin_card.pack(pady=8, padx=5, fill="x")
        ctk.CTkLabel(skin_card, text="🎨 Скин (только для Microsoft)",
                     font=FONT_H2, text_color=C["text"]).pack(pady=(10, 5), padx=15, anchor="w")
        self.skin_variant = ctk.StringVar(value="classic")
        ctk.CTkSegmentedButton(skin_card, values=["classic", "slim"],
                                variable=self.skin_variant).pack(pady=5, padx=15, fill="x")
        ctk.CTkButton(skin_card, text="📤 Загрузить скин (PNG)",
                      command=self.upload_skin,
                      fg_color=C["accent"], text_color="#000",
                      hover_color=C["accent_hover"]).pack(pady=5, padx=15, fill="x")
        ctk.CTkButton(skin_card, text="🗑 Сбросить скин",
                      command=self.reset_skin,
                      fg_color=C["card"], hover_color=C["danger"]).pack(pady=(0, 10), padx=15, fill="x")

        # Кэш
        cache_card = ctk.CTkFrame(scroll, fg_color=C["card_alt"])
        cache_card.pack(pady=8, padx=5, fill="x")
        ctk.CTkLabel(cache_card, text="🧹 Обслуживание", font=FONT_H2,
                     text_color=C["text"]).pack(pady=(10, 5), padx=15, anchor="w")
        ctk.CTkButton(cache_card, text="Очистить временные файлы",
                      command=self.clear_cache,
                      fg_color=C["card"], hover_color=C["danger"]).pack(pady=(5, 10), padx=15, fill="x")

        # О программе
        about = ctk.CTkFrame(scroll, fg_color=C["card_alt"])
        about.pack(pady=8, padx=5, fill="x")
        ctk.CTkLabel(about, text="ℹ️ О программе", font=FONT_H2,
                     text_color=C["text"]).pack(pady=(10, 5), padx=15, anchor="w")
        ctk.CTkLabel(about, text=(
            "Python Minecraft Launcher v4.0\n"
            "Open-source проект\n\n"
            "• minecraft-launcher-lib\n"
            "• CustomTkinter\n"
            "• Modrinth API"
        ), font=FONT_SMALL, text_color=C["text_dim"],
            justify="left").pack(pady=(0, 10), padx=15, anchor="w")

    def browse_java(self):
        path = filedialog.askopenfilename(title="Выберите java")
        if path:
            self.entry_java.delete(0, "end")
            self.entry_java.insert(0, path)
            self.config["java_path"] = path
            save_config(self.config)
            messagebox.showinfo("Java", "Путь сохранён.")

    def detect_and_show_java(self):
        paths = detect_java()
        if not paths:
            messagebox.showinfo("Java", "Установленные Java не найдены.")
            return
        win = ctk.CTkToplevel(self)
        win.title("Установленные Java")
        win.geometry("600x400")
        win.configure(fg_color=C["bg"])
        ctk.CTkLabel(win, text="Найденные установки Java:", font=FONT_H2,
                     text_color=C["accent"]).pack(pady=10)
        frame = ctk.CTkScrollableFrame(win, fg_color=C["card"])
        frame.pack(fill="both", expand=True, padx=10, pady=10)
        for p in paths:
            ctk.CTkButton(frame, text=p, anchor="w",
                          fg_color=C["card_alt"], hover_color=C["accent_hover"],
                          command=lambda path=p, w=win: self._apply_java(path, w)
                          ).pack(fill="x", pady=2)

    def _apply_java(self, path, win):
        self.entry_java.delete(0, "end")
        self.entry_java.insert(0, path)
        self.config["java_path"] = path
        save_config(self.config)
        win.destroy()
        messagebox.showinfo("Java", f"Выбран: {path}")

    def upload_skin(self):
        if not self.login_data:
            self.show_error("Сначала войдите через Microsoft.")
            return
        path = filedialog.askopenfilename(title="Выберите PNG-скин",
                                           filetypes=[("PNG", "*.png")])
        if not path:
            return
        variant = "slim" if self.skin_variant.get() == "slim" else "classic"
        try:
            with open(path, "rb") as f:
                resp = requests.post(
                    "https://api.minecraftservices.com/minecraft/profile/skins",
                    headers={"Authorization": f"Bearer {self.login_data['access_token']}"},
                    files={"file": ("skin.png", f, "image/png")},
                    data={"variant": variant}, timeout=30,
                )
            if resp.ok:
                messagebox.showinfo("Скин", "✅ Скин загружен!")
            else:
                self.show_error(f"Ошибка {resp.status_code}: {resp.text[:200]}")
        except Exception as e:
            self.show_error(f"Ошибка: {e}")

    def reset_skin(self):
        if not self.login_data:
            self.show_error("Сначала войдите через Microsoft.")
            return
        try:
            resp = requests.delete(
                "https://api.minecraftservices.com/minecraft/profile/skins/active",
                headers={"Authorization": f"Bearer {self.login_data['access_token']}"},
                timeout=30,
            )
            if resp.ok:
                messagebox.showinfo("Скин", "✅ Скин сброшен!")
            else:
                self.show_error(f"Ошибка {resp.status_code}")
        except Exception as e:
            self.show_error(f"Ошибка: {e}")

    def clear_cache(self):
        try:
            if os.path.isdir(self.tmp_dir):
                for f in os.listdir(self.tmp_dir):
                    p = os.path.join(self.tmp_dir, f)
                    if os.path.isfile(p):
                        os.remove(p)
                    elif os.path.isdir(p):
                        shutil.rmtree(p)
            messagebox.showinfo("Очистка", "✅ Временные файлы удалены")
        except Exception as e:
            self.show_error(f"Ошибка: {e}")

    # ==================================================
    def update_status(self, text, color=None):
        color = color or C["text"]
        self.after(0, lambda: self.label_status.configure(text=text, text_color=color))

    def show_error(self, message):
        self.after(0, lambda: messagebox.showerror("Ошибка", message))


if __name__ == "__main__":
    app = MinecraftLauncher()
    app.mainloop()