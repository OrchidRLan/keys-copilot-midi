"""One searchable sound list. Network and file work stays off the Tk thread."""

import tkinter as tk
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
from tkinter import filedialog, messagebox, ttk

from . import live_setup
from .live import LiveClient
from .portable import LIVE, ROLAND, resolve, synth_port
from .roland import TONE_COUNT, load_catalog
from .sets import read_set
from .sounds import (
    ALL,
    DAW,
    FILE,
    GO,
    WIN,
    file_sounds,
    go_port,
    live_sounds,
    roland_sounds,
    search,
    target,
    windows_sounds,
)

BG, INK, MUTED, BLUE = "#f1f5fb", "#14243c", "#50627b", "#1453c5"
PAGE = 250


class Browser:
    def __init__(self, app, automatic=True):
        self.app = app
        self.root = app.root
        self.folder = app.path.parent
        self.groups = {
            WIN: windows_sounds(),
            GO: roland_sounds(load_catalog(self.folder)),
            DAW: [],
            FILE: [],
        }
        self.window = None
        self.inbox = SimpleQueue()
        self.work = set()
        self.timer = None
        self.remote_playing = False
        self.live_status = "Live offline"
        self.go_status = ""
        self.client = None
        self.last_ports = {}
        self.preview_id = 0
        self.closing = False
        self.root.after(100, self.poll)
        if automatic:
            self.scan_live()
            if any(
                "roland" in p.lower() or "gokeys" in p.lower().replace(":", "")
                for p in app.outputs
            ):
                self.load_roland()

    def job(self, kind, work):
        if kind in self.work:
            return
        self.work.add(kind)
        request = self.preview_id if kind == "preview" else None

        def run():
            try:
                data = work()
            except Exception as exc:  # noqa: BLE001 - propagate worker failures to the Tk thread.
                self.inbox.put(
                    (kind, request, str(exc) or "Operation unavailable. Try again.")
                )
            else:
                self.inbox.put((kind, data, ""))

        Thread(target=run, daemon=True).start()

    def scan_live(self):
        if (
            self.work.intersection({"scan", "preview", "stop", "use"})
            or self.remote_playing
        ):
            return
        self.groups[DAW] = []
        self.last_ports = {k: v for k, v in self.last_ports.items() if k == GO}
        self.live_status = "Scanning Live…"
        self.client = LiveClient(token=live_setup.token_at(live_setup.library()))
        self.job(
            "scan",
            lambda: self.client.scan(
                on_progress=lambda batch: self.inbox.put(
                    ("rows", live_sounds(batch), "")
                )
            ),
        )

    def load_roland(self):
        if len(self.groups[GO]) == TONE_COUNT:
            return
        self.go_status = "Fetching Roland’s tone list…"
        self.job(
            "catalog", lambda: roland_sounds(load_catalog(self.folder, download=True))
        )

    def refresh(self):
        self.scan_live()
        if self.window:
            self.load_roland()
            self.update_table()
            self.status()

    def poll(self):
        if self.closing:
            return
        redraw = False
        try:
            while True:
                kind, data, error = self.inbox.get_nowait()
                self.work.discard(kind)
                if kind == "rows":
                    self.groups[DAW].extend(data)
                    redraw = True
                elif kind == "scan":
                    self.live_status = error or self.client.status
                    redraw = True
                elif kind == "catalog":
                    self.go_status = error
                    if not error:
                        self.groups[GO] = data
                    redraw = True
                elif kind == "file":
                    if not error:
                        self.groups[FILE] = data
                    if self.window:
                        if error or not data:
                            self.notice(
                                error or "No playable instrument names in this Set.",
                                True,
                            )
                        else:
                            self.query.set("")
                            self.source.set(FILE)
                            self.reset_table()
                elif kind == "preview":
                    if data != self.preview_id or not self.window:
                        if not error:
                            self.job("stop", self.client.stop_preview)
                    elif error:
                        self.notice(error, True)
                    else:
                        self.remote_playing = True
                        self.notice(
                            "Live Browser preview. Some devices have no preview audio."
                        )
                        self.timer = self.root.after(2600, self.stop)
                elif kind == "use" and self.window:
                    if error:
                        self.notice(error, True)
                    elif data:
                        self.on_track(data)
                    else:
                        self.notice("Check the track in Live and refresh the list.")
                elif error and self.window:
                    self.notice(error, True)
        except Empty:
            pass
        if self.window:
            if redraw:
                self.update_table()
                self.status()
            self.controls()
        self.root.after(160, self.poll)

    def open(self):
        if self.window:
            self.window.lift()
            return
        a = self.app
        p = a.px
        top = self.window = tk.Toplevel(self.root)
        top.title("Browse sounds")
        top.transient(self.root)
        top.configure(bg=BG)
        top.geometry(f"{p(910)}x{p(640)}")
        top.minsize(p(810), p(590))
        top.protocol("WM_DELETE_WINDOW", self.close)
        top.bind(
            "<Escape>", lambda e: self.stop() if self.is_playing() else self.close()
        )
        top.grab_set()
        outer = tk.Frame(top, bg=BG)
        outer.pack(fill="both", expand=True, padx=p(23), pady=p(16))

        def row():
            f = tk.Frame(outer, bg=BG)
            f.pack(fill="x")
            return f

        head = row()
        a.text(head, "Browse sounds", 24, INK, True).pack(side="left")
        for label, fn in [
            ("Refresh", self.refresh),
            ("Live setup", self.setup_live),
            ("Open .als…", self.open_set),
        ]:
            a.button(head, label, fn).pack(side="right", padx=(p(7), 0))
        self.summary = a.text(outer, "", 13, MUTED)
        self.summary.pack(fill="x", pady=(p(5), p(11)))
        filters = row()
        self.query = tk.StringVar(top)
        self.source = tk.StringVar(top, ALL)
        pick = ttk.Combobox(
            filters,
            values=[ALL, WIN, GO, DAW, FILE],
            state="readonly",
            textvariable=self.source,
            width=14,
            font=a.font(15),
        )
        pick.pack(side="right", padx=(p(10), 0))
        a.text(filters, "Search", 14, INK, True).pack(side="left", padx=(0, p(9)))
        entry = tk.Entry(
            filters,
            textvariable=self.query,
            relief="flat",
            bg="white",
            fg=INK,
            insertbackground=BLUE,
            font=a.font(16),
            highlightthickness=1,
            highlightbackground="#bccde2",
            highlightcolor=BLUE,
        )
        entry.pack(side="left", fill="both", expand=True, ipadx=p(6))
        for var in (self.query, self.source):
            var.trace_add("write", self.reset_table)
        a.style.configure(
            "Library.Treeview",
            font=a.font(14),
            rowheight=p(31),
            background="white",
            fieldbackground="white",
            foreground=INK,
            borderwidth=0,
        )
        a.style.map(
            "Library.Treeview",
            background=[("selected", "#d6e7ff")],
            foreground=[("selected", "#103c7c")],
        )
        a.style.configure(
            "Library.Treeview.Heading",
            font=a.font(13, True),
            foreground=MUTED,
            background="#e3ebf7",
            padding=p(5),
        )
        body = tk.Frame(outer, bg="white")
        body.pack(fill="both", expand=True, pady=(p(12), p(6)))
        table = self.table = ttk.Treeview(
            body,
            style="Library.Treeview",
            columns=("name", "source", "info"),
            show="headings",
            selectmode="browse",
            height=6,
        )
        for k, title, width in (
            ("name", "Sound", 315),
            ("source", "Source", 128),
            ("info", "Track or family", 330),
        ):
            table.heading(k, text=title, anchor="w")
            table.column(k, anchor="w", width=p(width), minwidth=p(75))
        scroll = ttk.Scrollbar(body, command=table.yview)
        table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        table.pack(side="left", fill="both", expand=True)
        table.tag_configure("even", background="#f6f9ff")
        table.bind("<<TreeviewSelect>>", self.select)
        table.bind(
            "<Double-1>",
            lambda e: (
                self.preview() if table.identify_region(e.x, e.y) == "cell" else None
            ),
        )
        table.bind("<space>", lambda e: self.preview())
        entry.bind("<Down>", lambda e: table.focus_set())
        top.bind("<Control-f>", lambda e: entry.focus_set())
        pager = row()
        self.tally = a.text(pager, "", 13, MUTED, True)
        self.tally.pack(side="left")
        self.next = a.button(pager, "Next", lambda: self.turn(1))
        self.prev = a.button(pager, "Back", lambda: self.turn(-1))
        self.next.pack(side="right")
        self.prev.pack(side="right", padx=p(6))
        self.routebar = tk.Frame(outer, bg=BG)
        self.routebar.pack(fill="x", pady=(p(3), p(3)))
        self.port_label = a.text(self.routebar, "", 13, MUTED, True)
        self.port = ttk.Combobox(
            self.routebar, state="readonly", font=a.font(14), width=26
        )
        self.channel = ttk.Combobox(
            self.routebar,
            state="readonly",
            font=a.font(14),
            values=list(range(1, 17)),
            width=6,
        )
        self.channel_label = a.text(self.routebar, "Channel", 13, MUTED, True)
        for combo in [self.port, self.channel]:
            combo.bind("<<ComboboxSelected>>", self.remember_port)
        self.detail = a.text(outer, "", 13, INK)
        self.detail.configure(wraplength=p(750), height=2)
        self.detail.pack(fill="x")
        actions = row()
        self.use_btn = a.button(actions, "Use sound", self.use, True)
        self.use_btn.pack(side="right")
        self.preview_btn = a.button(actions, "Preview", self.preview)
        self.preview_btn.pack(side="right", padx=p(8))
        self.feedback = a.text(actions, "", 13, BLUE, True)
        self.feedback.configure(wraplength=p(475))
        self.feedback.pack(side="left", fill="x", expand=True)
        self.item = None
        self.page = 0
        self.shown = []
        self.load_roland()
        if not self.groups[DAW]:
            self.scan_live()
        if a.sound.get() == ROLAND:
            self.source.set(GO)
        elif a.sound.get() == LIVE:
            self.source.set(DAW)
        self.status()
        self.update_table()
        entry.focus_set()

    def status(self):
        go = self.go_status or f"{len(self.groups[GO]):,} Roland"
        live = self.live_status
        if live.startswith("Open Live"):
            live = "Live offline · see Live setup"
        if "read only" in live or live.startswith("Scanning"):
            live += f" ({len(self.groups[DAW]):,})"
        self.summary.configure(text=f"128 Windows    /    {go}    /    {live}"[:125])

    def turn(self, delta):
        self.page += delta
        self.update_table(False)

    def reset_table(self, *_):
        self.page = 0
        self.update_table(False)

    def update_table(self, keep=True):
        sounds = [s for g in (WIN, DAW, GO, FILE) for s in self.groups[g]]
        hits = search(sounds, self.query.get(), self.source.get())
        if not keep:
            self.item = None
        if self.item and self.item in hits:
            self.page = hits.index(self.item) // PAGE
        self.page = max(0, min(self.page, (len(hits) - 1) // PAGE))
        start = self.page * PAGE
        end = min(start + PAGE, len(hits))
        self.tally.configure(
            text=f"{start + 1}–{end} of {len(hits):,} entries" if hits else "No matches"
        )
        self.prev.configure(state="normal" if start else "disabled")
        self.next.configure(state="normal" if end < len(hits) else "disabled")
        shown = hits[start:end]
        if shown == self.shown and keep and shown:
            return
        y = self.table.yview()[0]
        self.shown = shown
        self.table.delete(*self.table.get_children())
        for i, s in enumerate(shown):
            self.table.insert(
                "",
                "end",
                iid=str(i),
                values=(s.name, s.source, s.info),
                tags=("even",) if i % 2 else (),
            )
        if shown:
            old = self.item in shown
            pos = shown.index(self.item) if old else 0
            self.table.selection_set(str(pos))
            self.table.focus(str(pos))
            self.table.yview_moveto(y if old else 0)
        self.select()

    def select(self, event=None):
        sel = self.table.selection()
        item = self.shown[int(sel[0])] if sel else None
        if item and item == self.item:
            return
        self.stop()
        self.item = item
        self.notice("")
        self.ports_changed()
        self.controls()

    def notice(self, text, error=False):
        if self.window:
            self.feedback.configure(
                text=str(text)[:170], fg="#a34319" if error else BLUE
            )

    def ports_changed(self):
        if not self.window:
            return
        a = self.app
        p = a.px
        r = self.item
        for widget in self.routebar.winfo_children():
            widget.pack_forget()
        if not r:
            text = "Try a shorter name or choose All sources."
        elif r.source == WIN:
            text = "Preview plays one note through Windows. Use sound saves it for this keyboard."
            if not synth_port(a.outputs):
                text = "Microsoft GS is unavailable. Choose another source."
        elif r.source == FILE:
            text = f"{r.info}  ·  Saved metadata only. Open the Set in Live, then refresh to play."
        elif r.source == GO or r.data.get("kind") == "track":
            outputs = [x for x in a.outputs if x != synth_port(a.outputs)]
            is_go = r.source == GO
            self.port_label.configure(
                text="GO:KEYS output" if is_go else "Live MIDI bus"
            )
            self.port_label.pack(side="left", padx=(0, p(12)))
            self.port.configure(values=outputs)
            self.port.pack(side="left", fill="x", expand=True)
            key = self.route_key()
            saved, channel = self.last_ports.get(key, ("", None))
            if is_go:
                if not saved and a.sound.get() == ROLAND:
                    saved = a.port.get()
                port = resolve(saved, outputs) if saved else go_port(outputs)
                text = "Choose your GO:KEYS output. Preview changes its hardware patch on channel 4."
                if not outputs:
                    text = "Connect a GO:KEYS 3 or 5 by USB for preview. These names come from Roland’s factory list."
                if r.data.get("ambiguous"):
                    text = "Roland lists two names at this address. Switching is disabled for this tone."
            else:
                port = resolve(saved or r.data.get("port"), outputs)
                channel = channel or r.data.get("channel")
                if (
                    not saved
                    and a.sound.get() == LIVE
                    and not (a.chosen and a.chosen.sound_name)
                ):
                    if not r.data.get("port"):
                        port = resolve(a.port.get(), outputs)
                    if port and port == a.port.get():
                        channel = channel or a.channel.get()
                self.channel_label.pack(side="left", padx=p(10))
                self.channel.pack(side="left")
                self.channel.set(str(channel or ""))
                text = f"{r.data['detail']}  ·  Match this track’s input bus and channel in Live. Set Monitor to In. Preview tests that route."
                if not outputs:
                    text = f"{r.data['detail']}  ·  Set up a virtual MIDI port to audition this track. Use Live setup for details."
            self.port.set(port or "")
        elif r.data.get("kind") == "preset":
            text = (
                r.data["detail"]
                + "  ·  "
                + (
                    "Add a track to try this preset on its own copy."
                    if r.data["can_use"]
                    else "No unique matching plug-in. Choose the preset in Live."
                )
            )
        elif not r.data.get("can_use"):
            text = f"{r.data['detail']}  ·  Read only. Open Live setup for preview and loading."
        else:
            text = f"{r.data['detail']}  ·  Live previews depend on the library. Plug-ins can include effects."
        self.detail.configure(text=text[:210])

    def route_key(self):
        return GO if self.item.source == GO else self.item.data["id"]

    def remember_port(self, event):
        self.stop()
        self.last_ports[self.route_key()] = (self.port.get(), self.channel.get())
        self.notice("")
        self.controls()

    def selected_target(self):
        channel = int(self.channel.get()) if self.channel.get() else None
        selection = target(self.item, self.app.outputs, self.port.get(), channel)
        if selection.sound == LIVE and resolve(
            self.app.device.get(), [selection.output]
        ):
            raise ValueError("Choose separate keyboard and Live ports.")
        return selection

    def is_playing(self):
        return (
            self.app.audition.playing or self.remote_playing or "preview" in self.work
        )

    def controls(self):
        r = self.item
        ready = r is not None and not self.work.intersection({"use", "stop"})
        preview = use = False
        label = "Use sound"
        if ready:
            if r.source == DAW and r.data["kind"] != "track":
                preview = r.data.get("can_preview")
                use = r.data.get("can_use")
                label = "Add track…"
            else:
                try:
                    self.selected_target()
                    preview = use = True
                    if r.source == DAW:
                        label = "Save route"
                except (ValueError, TypeError):
                    if r.source == DAW and r.data["can_use"]:
                        label = "Show track"
                        use = True
        playing = self.is_playing()
        self.preview_btn.configure(
            text="Stop" if playing else "Preview",
            state="normal" if preview or playing else "disabled",
        )
        self.use_btn.configure(
            text=label,
            state="normal" if use and not playing else "disabled",
            bg=BLUE if use and not playing else "#e0eafb",
            disabledforeground=MUTED,
        )

    def stop(self):
        self.preview_id += 1
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        if self.remote_playing:
            self.remote_playing = False
            self.job("stop", self.client.stop_preview)
        if self.app.audition.playing:
            try:
                self.app.audition.stop()
            except (ValueError, RuntimeError, OSError) as exc:
                self.notice(exc, True)
        if self.window:
            self.controls()

    def preview(self):
        if self.is_playing():
            self.stop()
            return
        if self.preview_btn["state"] == "disabled":
            return
        r = self.item
        if r.source == DAW and r.data["kind"] == "browser":
            number = self.preview_id

            def play():
                self.client.preview(r.data)
                return number

            self.job("preview", play)
            self.notice("Requesting Live preview…")
        else:
            try:
                config = self.selected_target()
                if not self.app.confirm_output(config, self.window):
                    return
                self.app.release()
                self.app.audition.start(config)
                self.timer = self.root.after(730, self.stop)
                self.notice("Sent C4 to " + config.output)
            except (ValueError, RuntimeError, OSError) as exc:
                self.notice(exc, True)
        self.controls()

    def use(self):
        if self.use_btn["state"] == "disabled":
            return
        r = self.item
        if r.source == DAW and self.use_btn["text"] != "Save route":
            if r.data["kind"] != "track" and not messagebox.askokcancel(
                "Add a MIDI track?",
                f"Load {r.name} on a new track in the current Live Set? Live may arm the new track. Existing clips are kept. Save the Set in Live to keep the new track.",
                parent=self.window,
            ):
                return
            self.notice("Waiting for Live…")
            self.job("use", lambda: self.client.use(r.data))
            self.controls()
            return
        try:
            selection = self.selected_target()
            if not self.app.confirm_output(selection, self.window):
                return
            self.app.choose(selection)
        except (ValueError, RuntimeError, OSError) as exc:
            self.notice(exc, True)
        else:
            self.close()

    def on_track(self, row):
        item = live_sounds([row])[0]
        self.groups[DAW] = [item] + [
            x
            for x in self.groups[DAW]
            if not (
                x.data["kind"] == "track"
                and x.name == item.name
                and x.data["track"] == row["track"]
            )
        ]
        self.query.set("")
        self.source.set(DAW)
        self.item = None
        self.reset_table()
        self.notice("Selected in Live. Match the MIDI bus to save routing.")

    def open_set(self):
        self.stop()
        path = filedialog.askopenfilename(
            title="Browse a saved Live Set",
            parent=self.window,
            filetypes=[("Ableton Live Set", "*.als")],
        )
        if path:
            self.notice("Reading instrument names…")
            self.job("file", lambda: file_sounds(read_set(Path(path))))

    def setup_live(self):
        self.stop()
        info = (
            "For live browsing and preview, select your Ableton User Library folder to install the optional KeysCopilotSounds control surface.\n\n"
            "Restart Live. In Settings → Tempo & MIDI, choose KeysCopilotSounds in an empty Control Surface slot. Leave Input and Output at None. Then click Refresh here.\n\n"
            "For keyboard playback, enable Track on a virtual MIDI input in Live. Match the instrument track’s bus and channel and set Monitor to In.\n\n"
            "Choose a User Library folder now?"
        )
        if not messagebox.askyesno("Live setup", info, parent=self.window):
            return
        path = filedialog.askdirectory(
            parent=self.window,
            title="Select Ableton User Library",
            initialdir=str(live_setup.library()),
            mustexist=True,
        )
        if not path:
            return
        try:
            live_setup.install(Path(path))
        except (OSError, ValueError) as exc:
            messagebox.showerror("Live setup", str(exc), parent=self.window)
        else:
            messagebox.showinfo(
                "Helper installed",
                "Restart Live and enable KeysCopilotSounds as a Control Surface with Input and Output at None. Click Refresh to connect.",
                parent=self.window,
            )

    def close(self):
        self.stop()
        self.window.destroy()
        self.window = None

    def shutdown(self):
        self.closing = True
        if self.window:
            self.close()
