"""Ventana de escritorio de QaesDownloader."""
from __future__ import annotations

import os
import sqlite3
import tempfile
import threading
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Queue
from tkinter import filedialog, messagebox, ttk

from media import Cancelled, MediaError, download_video, inspect_video, normalize
from storage import Library, publish_video

APP_NAME = "QaesDownloader"
VERSION = "1.0.0"
MAX_LINKS = 12

BG = "#f6f5fb"
PANEL = "#ffffff"
INK = "#231b36"
MUTED = "#625a73"
PURPLE = "#6438db"
LAVENDER = "#efe9ff"
BORDER = "#ddd6ed"


@dataclass
class Item:
    url: str
    video: dict | None = None
    quality: int = 0
    status: str = "Pendiente"
    detail: str = ""
    saved: Path | None = None


class DownloaderWindow:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.library = Library()
        self.folder = self.library.folder()
        self.items: dict[str, Item] = {}
        self.history_paths: dict[str, Path] = {}
        self.events: Queue = Queue()
        self.cancel_event = threading.Event()
        self.busy = False
        self.close_when_done = False

        root.title(f"{APP_NAME} {VERSION}")
        root.geometry("934x654")
        root.minsize(730, 570)
        root.configure(background=BG)
        icon = Path(__file__).parent / "assets" / "qaes.ico"
        if icon.is_file():
            root.iconbitmap(str(icon))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self._styles()
        self._layout()
        self._display_folder()
        self._refresh_history()
        self._refresh_actions()
        self.input.focus_set()
        root.after(80, self._poll)

    def _styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10), background=BG, foreground=INK)
        style.configure("Surface.TFrame", background=PANEL)
        style.configure("Header.TLabel", font=("Segoe UI", 27, "bold"))
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Surface.TLabel", background=PANEL)
        style.configure("Hint.TLabel", background=PANEL, foreground=MUTED)
        style.configure("Section.TLabel", background=PANEL, font=("Segoe UI", 11, "bold"))
        style.configure("TButton", padding=(12, 7), bordercolor=BORDER, background=PANEL)
        style.map("TButton", background=[("active", LAVENDER)])
        style.configure("Primary.TButton", padding=(14, 7), background=PURPLE, foreground="white")
        style.map(
            "Primary.TButton",
            background=[("disabled", "#e9e2f9"), ("active", "#5129c4")],
            foreground=[("disabled", "#655781"), ("!disabled", "white")],
        )
        style.configure("TNotebook", borderwidth=0, background=BG)
        style.configure("TNotebook.Tab", padding=(17, 7), background=BG)
        style.map("TNotebook.Tab", background=[("selected", PANEL)], foreground=[("selected", PURPLE)])
        style.configure("Treeview", rowheight=30, background=PANEL, fieldbackground=PANEL, bordercolor=BORDER)
        style.configure("Treeview.Heading", padding=(8, 7), font=("Segoe UI", 10, "bold"), background=LAVENDER)
        style.map("Treeview", background=[("selected", LAVENDER)], foreground=[("selected", "#3e2392")])
        style.configure("TCombobox", fieldbackground=PANEL, background=PANEL, padding=(6, 5))
        style.map("TCombobox", fieldbackground=[("readonly", PANEL)])
        style.configure("Horizontal.TProgressbar", troughcolor=LAVENDER, background=PURPLE, bordercolor=BORDER)

    def _layout(self):
        outer = ttk.Frame(self.root, padding=(24, 17))
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 12))
        ttk.Label(header, text=APP_NAME, style="Header.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(header, text="Descarga videos públicos en MP4", style="Muted.TLabel").grid(
            row=1, column=0, sticky="w"
        )
        header.columnconfigure(0, weight=1)
        ttk.Button(header, text="Abrir carpeta", command=self.open_folder).grid(
            row=0, column=1, rowspan=2, sticky="e"
        )

        tabs = ttk.Notebook(outer)
        tabs.pack(fill="both", expand=True)
        links = ttk.Frame(tabs, padding=16, style="Surface.TFrame")
        history = ttk.Frame(tabs, padding=16, style="Surface.TFrame")
        tabs.add(links, text="Enlaces")
        tabs.add(history, text="Historial")
        self._links_tab(links)
        self._history_tab(history)

        folder_line = ttk.Frame(outer)
        folder_line.pack(fill="x", pady=(11, 0))
        self.folder_text = tk.StringVar()
        ttk.Label(folder_line, textvariable=self.folder_text, style="Muted.TLabel").pack(
            side="left", fill="x", expand=True
        )
        self.change_folder_button = ttk.Button(folder_line, text="Cambiar carpeta…", command=self.choose_folder)
        self.change_folder_button.pack(side="right", padx=(10, 0))
        folder_line.bind("<Configure>", lambda event: self._display_folder())

        footer = ttk.Frame(outer)
        footer.pack(fill="x", pady=(8, 0))
        self.status = tk.StringVar(value="Pega un enlace para empezar.")
        ttk.Label(footer, textvariable=self.status, style="Muted.TLabel").pack(side="left", fill="x", expand=True)
        self.cancel_button = ttk.Button(footer, text="Cancelar", command=self.cancel)
        self.cancel_button.pack(side="right")
        self.progress = ttk.Progressbar(footer, length=110, maximum=100)
        self.progress.pack(side="right", padx=(8, 10))

    def _links_tab(self, parent):
        ttk.Label(parent, text="Enlaces de video", style="Section.TLabel").pack(anchor="w")
        ttk.Label(
            parent,
            text="Pega hasta 12 direcciones separadas por espacios o saltos de línea.",
            style="Hint.TLabel",
        ).pack(anchor="w", pady=(3, 7))
        form = ttk.Frame(parent, style="Surface.TFrame")
        form.pack(fill="x", pady=(0, 12))
        form.columnconfigure(0, weight=1)
        self.input = tk.Text(
            form, height=3, width=1, font=("Segoe UI", 10), wrap="word", undo=True,
            bg=PANEL, fg=INK, insertbackground=INK, relief="flat", padx=8, pady=6,
            highlightthickness=1, highlightbackground=BORDER, highlightcolor=PURPLE,
        )
        self.input.grid(row=0, column=0, rowspan=2, sticky="nsew", padx=(0, 8))
        self.input.bind("<Control-Return>", self._analyze_key)
        self.input.bind("<Tab>", self._focus_next)
        self.paste_button = ttk.Button(form, text="Pegar", command=self.paste)
        self.paste_button.grid(row=0, column=1, sticky="ew", pady=(0, 4))
        self.analyze_button = ttk.Button(form, text="Analizar enlaces", command=self.analyze, style="Primary.TButton")
        self.analyze_button.grid(row=1, column=1, sticky="ew")

        self.table = self._tree(parent, [
            ("title", "Video", 355, True),
            ("site", "Sitio", 145, False),
            ("status", "Estado", 117, False),
        ])
        self.table.bind("<<TreeviewSelect>>", self._refresh_actions)
        self.table.bind("<Delete>", self._remove_key)
        self.table.bind("<Double-1>", lambda _event: self._open_saved())

        self.detail = tk.StringVar()
        self.detail_label = ttk.Label(parent, textvariable=self.detail, style="Hint.TLabel", anchor="w")
        self.detail_label.pack(fill="x", pady=(7, 4))
        parent.bind("<Configure>", lambda event: self.detail_label.configure(wraplength=max(300, event.width - 32)))

        actions = ttk.Frame(parent, style="Surface.TFrame")
        actions.pack(fill="x", pady=(5, 0))
        ttk.Label(actions, text="Calidad", style="Surface.TLabel").pack(side="left", padx=(0, 8))
        self.quality = ttk.Combobox(actions, state="disabled", width=18)
        self.quality.pack(side="left")
        self.quality.bind("<<ComboboxSelected>>", self._select_quality)
        self.remove_button = ttk.Button(actions, text="Quitar enlace", command=self.remove)
        self.remove_button.pack(side="left", padx=8)
        self.all_button = ttk.Button(
            actions, text="Descargar todos", command=lambda: self.download(all_items=True), style="Primary.TButton"
        )
        self.all_button.pack(side="right")
        self.download_button = ttk.Button(actions, text="Descargar MP4", command=self.download)
        self.download_button.pack(side="right", padx=7)

    def _history_tab(self, parent):
        self.history_table = self._tree(parent, [
            ("title", "Video", 425, True),
            ("when", "Guardado el", 147, False),
        ])
        self.history_table.bind("<<TreeviewSelect>>", self._history_selection)
        self.history_table.bind("<Double-1>", lambda _event: self.open_recent())
        bottom = ttk.Frame(parent, style="Surface.TFrame")
        bottom.pack(fill="x", pady=(12, 0))
        self.history_status = tk.StringVar()
        ttk.Label(bottom, textvariable=self.history_status, style="Hint.TLabel").pack(side="left", fill="x", expand=True)
        self.open_recent_button = ttk.Button(bottom, text="Abrir video", command=self.open_recent)
        self.open_recent_button.pack(side="right")
        self.clear_button = ttk.Button(bottom, text="Limpiar historial", command=self.clear_history)
        self.clear_button.pack(side="right", padx=8)

    @staticmethod
    def _tree(parent, columns):
        frame = ttk.Frame(parent, style="Surface.TFrame")
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=[col[0] for col in columns], show="headings", selectmode="browse")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        for key, title, width, stretch in columns:
            tree.heading(key, text=title, anchor="w")
            tree.column(key, width=width, minwidth=width // 2, stretch=stretch)
        scroll.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        return tree

    @staticmethod
    def _focus_next(event):
        event.widget.tk_focusNext().focus_set()
        return "break"

    def _analyze_key(self, _event):
        self.analyze()
        return "break"

    def _remove_key(self, _event):
        self.remove()
        return "break"

    def paste(self):
        try:
            text = self.root.clipboard_get().strip()
        except tk.TclError:
            self.status.set("El portapapeles no contiene texto.")
            return
        prefix = "\n" if self.input.get("1.0", "end-1c").strip() else ""
        self.input.insert("end", prefix + text)
        self.input.focus_set()

    def analyze(self):
        if self.busy:
            return
        links = self.input.get("1.0", "end-1c").split()
        if not links:
            self.status.set("Pega un enlace para empezar.")
            return
        pending = []
        known = {item.url for item in self.items.values() if item.video is not None}
        try:
            for link in links:
                url = normalize(link)
                if url not in known:
                    pending.append(url)
                    known.add(url)
        except MediaError as error:
            self.status.set(str(error))
            return
        if not pending:
            self.status.set("Esos enlaces ya están en la lista.")
            return
        if len(pending) > MAX_LINKS:
            self.status.set(f"Analiza hasta {MAX_LINKS} enlaces por lote.")
            return

        for key in list(self.items):
            if self.items[key].url in pending:
                self._remove_item(key)
        jobs = []
        for url in pending:
            key = self.table.insert("", "end")
            self.items[key] = Item(url)
            self._show_item(key)
            jobs.append((key, url))
        self.table.selection_set(jobs[0][0])
        self.table.see(jobs[0][0])
        self.input.delete("1.0", "end")
        self._run(self._analyze_worker, jobs)

    def download(self, all_items=False):
        if self.busy:
            return
        keys = list(self.items) if all_items else self.table.selection()
        jobs = [
            (key, item.url, item.video["title"], item.video["qualities"][item.quality]["id"])
            for key in keys
            if (item := self.items[key]).video is not None and item.saved is None
        ]
        if jobs:
            self._run(self._download_worker, jobs, self.folder)

    def _run(self, worker, *args):
        self.busy = True
        self.cancel_event.clear()
        self.status.set("Preparando…")
        self._refresh_actions()
        threading.Thread(target=worker, args=args, daemon=True).start()

    def _check_cancelled(self):
        if self.cancel_event.is_set():
            raise Cancelled

    def _analyze_worker(self, jobs):
        checked = 0
        key = None
        try:
            for index, (key, url) in enumerate(jobs, 1):
                self._check_cancelled()
                self.events.put(("begin", key, "Analizando", index, len(jobs)))
                try:
                    self.events.put(("analyzed", key, inspect_video(url, self._check_cancelled)))
                    checked += 1
                except MediaError as error:
                    self.events.put(("problem", key, str(error)))
            self.events.put(("finish", f"Videos disponibles: {checked} de {len(jobs)}."))
        except Cancelled:
            self.events.put(("cancelled", key))
        except Exception:
            self.events.put(("failed", key, "Ocurrió un error al analizar los enlaces."))

    def _download_worker(self, jobs, folder):
        saved = 0
        key = None
        try:
            folder.mkdir(parents=True, exist_ok=True)
            for index, (key, url, title, quality) in enumerate(jobs, 1):
                self._check_cancelled()
                self.events.put(("begin", key, "Descargando", index, len(jobs)))
                try:
                    with tempfile.TemporaryDirectory(prefix="qaes-", dir=folder) as temporary:
                        video = download_video(
                            url, quality, Path(temporary),
                            lambda value: self.events.put(("progress", key, value)),
                            self._check_cancelled,
                        )
                        self._check_cancelled()
                        destination = publish_video(video, folder, title)
                    self.events.put(("saved", key, destination))
                    saved += 1
                except (MediaError, OSError) as error:
                    message = str(error) if isinstance(error, MediaError) else "Comprueba que puedes escribir en la carpeta y que hay espacio."
                    self.events.put(("problem", key, message))
            self.events.put(("finish", f"Videos guardados: {saved} de {len(jobs)}."))
        except Cancelled:
            self.events.put(("cancelled", key))
        except OSError:
            self.events.put(("failed", key, "No se pudo acceder a la carpeta de destino. Elige otra carpeta."))
        except Exception:
            self.events.put(("failed", key, "Ocurrió un error al guardar los videos."))

    def _poll(self):
        try:
            while True:
                self._receive(self.events.get_nowait())
                if self.close_when_done and not self.busy:
                    self.root.destroy()
                    return
        except Empty:
            self.root.after(80, self._poll)

    def _receive(self, event):
        kind, *values = event
        if kind in {"finish", "cancelled", "failed"}:
            self._finish(kind, values)
            return

        key, *data = values
        item = self.items[key]
        if kind == "begin":
            action, index, total = data
            self.progress.stop()
            self.progress.configure(mode="indeterminate", value=0)
            self.progress.start(15)
            item.status = action + "…"
            item.detail = ""
            if not self.cancel_event.is_set():
                self.status.set(f"{action} {index} de {total}…")
        elif kind == "progress":
            value = int(data[0])
            self.progress.stop()
            self.progress.configure(mode="determinate", value=value)
            item.status = f"Descargando {value} %"
        elif kind == "analyzed":
            item.video = data[0]
            item.status = "Listo"
            item.detail = ""
        elif kind == "problem":
            item.status = "Error"
            item.detail = data[0]
        elif kind == "saved":
            item.saved = data[0]
            item.status = "Guardado"
            item.detail = item.saved.name
            try:
                self.library.remember(item.video["title"], item.saved)
                self._refresh_history()
            except sqlite3.Error:
                item.detail = "Video guardado. El historial no pudo registrar la descarga."
        self._show_item(key)
        self._refresh_actions()

    def _finish(self, kind, values):
        self.busy = False
        self.progress.stop()
        self.progress.configure(mode="determinate", value=0)
        if kind == "finish":
            message = values[0]
        else:
            key = values[0]
            message = "Operación cancelada." if kind == "cancelled" else values[1]
            if key is not None:
                item = self.items[key]
                if item.saved is None:
                    item.status = "Cancelado" if kind == "cancelled" else "Error"
                    item.detail = message
                    self._show_item(key)
            for other_key, item in self.items.items():
                if item.status == "Pendiente":
                    item.status = "Sin analizar"
                    self._show_item(other_key)
        self.status.set(message)
        self._refresh_actions()

    def _show_item(self, key):
        item = self.items[key]
        video = item.video or {}
        site = video.get("site") or ""
        self.table.item(key, values=(video.get("title") or item.url, site, item.status))

    def _selected(self):
        keys = self.table.selection()
        return self.items.get(keys[0]) if keys else None

    def _refresh_actions(self, _event=None):
        item = self._selected()
        choices = item.video["qualities"] if item and item.video else []
        available = [choice["label"] for choice in choices]
        self.quality.configure(values=available, state="readonly" if available and not self.busy and item.saved is None else "disabled")
        if available:
            self.quality.current(item.quality)
        else:
            self.quality.set("")
        detail = item.detail if item else ""
        if item and not detail and item.video:
            duration = item.video["duration"]
            if duration is not None and duration >= 0:
                minutes, seconds = divmod(int(duration), 60)
                detail = f"{minutes}:{seconds:02d}  ·  {item.video['site']}"
        self.detail.set(detail or " ")

        self._enable(self.download_button, bool(available and not self.busy and item.saved is None))
        self._enable(self.all_button, not self.busy and any(i.video and i.saved is None for i in self.items.values()))
        self._enable(self.remove_button, item is not None and not self.busy)
        self._enable(self.analyze_button, not self.busy)
        self._enable(self.paste_button, not self.busy)
        self._enable(self.change_folder_button, not self.busy)
        self._enable(self.cancel_button, self.busy and not self.cancel_event.is_set())
        self.input.configure(state="disabled" if self.busy else "normal")

    @staticmethod
    def _enable(widget, enabled):
        widget.state(["!disabled"] if enabled else ["disabled"])

    def _select_quality(self, _event):
        item = self._selected()
        if item is not None and self.quality.current() >= 0:
            item.quality = self.quality.current()

    def _remove_item(self, key):
        self.table.delete(key)
        del self.items[key]

    def remove(self):
        keys = self.table.selection()
        if keys and not self.busy:
            self._remove_item(keys[0])
            self._refresh_actions()

    def cancel(self):
        if self.busy:
            self.cancel_event.set()
            self.status.set("Cancelando…")
            self._refresh_actions()

    def close(self):
        if not self.busy:
            self.root.destroy()
        elif messagebox.askyesno(APP_NAME, "¿Cancelar la operación y cerrar?", parent=self.root):
            self.close_when_done = True
            self.cancel()

    def choose_folder(self):
        chosen = filedialog.askdirectory(
            parent=self.root, initialdir=self.folder if self.folder.is_dir() else self.folder.parent,
            title="Guardar los videos en",
        )
        if chosen:
            self.folder = Path(chosen)
            self._display_folder()
            try:
                self.library.set_folder(self.folder)
            except sqlite3.Error:
                self.status.set("La carpeta se usará durante esta sesión.")

    def _display_folder(self):
        path = str(self.folder)
        limit = max(36, (self.root.winfo_width() - 225) // 8)
        if len(path) > limit:
            path = "…" + path[-(limit - 1):]
        self.folder_text.set("Guardar en  " + path)

    def open_folder(self):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            os.startfile(self.folder)
        except OSError:
            messagebox.showerror(APP_NAME, "No se pudo abrir la carpeta de destino.", parent=self.root)

    def _open_file(self, path):
        if not path:
            return
        try:
            if not path.is_file():
                raise FileNotFoundError
            os.startfile(path)
        except OSError:
            messagebox.showerror(APP_NAME, "El archivo no está disponible o Windows no puede abrirlo.", parent=self.root)

    def _open_saved(self):
        item = self._selected()
        if item:
            self._open_file(item.saved)

    def _refresh_history(self):
        rows = self.library.recent()
        for key in self.history_table.get_children():
            self.history_table.delete(key)
        self.history_paths.clear()
        for title, path, timestamp in rows:
            key = self.history_table.insert("", "end", values=(title, timestamp))
            self.history_paths[key] = Path(path)
        self.history_status.set(f"Descargas recientes: {len(rows)}" if rows else "Aún no hay descargas.")
        self._enable(self.clear_button, bool(rows))
        self._history_selection()

    def _history_selection(self, _event=None):
        self._enable(self.open_recent_button, bool(self.history_table.selection()))

    def open_recent(self):
        keys = self.history_table.selection()
        if keys:
            self._open_file(self.history_paths.get(keys[0]))

    def clear_history(self):
        if messagebox.askyesno(APP_NAME, "¿Vaciar el historial de descargas?", parent=self.root):
            try:
                self.library.clear()
                self._refresh_history()
            except sqlite3.Error:
                messagebox.showerror(APP_NAME, "No se pudo limpiar el historial.", parent=self.root)


def main():
    root = tk.Tk()
    try:
        DownloaderWindow(root)
    except (OSError, sqlite3.Error) as error:
        messagebox.showerror(APP_NAME, f"No se pudo iniciar el almacenamiento local.\n\n{error}", parent=root)
        root.destroy()
        return
    root.mainloop()


if __name__ == "__main__":
    main()
