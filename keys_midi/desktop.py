"""Desktop setup and playable monitor. All Tk events run on the GUI thread."""

import tkinter as tk
from dataclasses import replace
from tkinter import messagebox, ttk

import mido

from .layout import Layout, label
from .portable import (
    EXTERNAL,
    FAMILIES,
    LIVE,
    LOCAL,
    PATCHES,
    QUICK,
    ROLAND,
    SIZES,
    SOURCES,
    SYNTH,
    Session,
    Setup,
    resolve,
    settings_path,
    synth_port,
)
from .sounds import Audition, go_port, with_input

BG, INK, MUTED, BLUE, NAVY = "#f1f5fb", "#14243c", "#50627b", "#1453c5", "#14243c"
AUTO = "Auto-detect keyboard"
SCREEN = "On-screen keys only"
CURRENT = "Keep patch"
ERRORS = (ValueError, OSError, RuntimeError, TypeError, KeyError, OverflowError)


class Desktop:
    def __init__(self, root, path=None, midi=mido):
        self.root, self.midi = root, midi
        self.path = path or settings_path()
        self.session = Session(midi)
        self.audition = Audition(self.session)
        self.chosen = None
        self.confirmed_ports = set()
        self.browser = None
        self.inputs, self.outputs = [], []
        self.saved = None
        self.dirty = False
        self.problem = ""
        self.mouse_note = None
        self.regions = []
        self.last_frame = None
        self.scale = min(
            root.winfo_fpixels("1i") / 96,
            root.winfo_screenwidth() / 970,
            root.winfo_screenheight() / 740,
        )
        self.px = lambda x: max(1, round(x * self.scale))
        root.title("Keys Copilot MIDI")
        root.geometry(f"{self.px(890)}x{self.px(635)}")
        root.minsize(self.px(780), self.px(600))
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.exit)
        root.bind("<Escape>", self.panic)
        root.bind("<ButtonRelease-1>", self.release, add="+")
        root.bind("<Unmap>", self.release, add="+")
        self.style = ttk.Style()
        self.style.theme_use("clam")
        self.style.configure(
            "TCombobox",
            padding=self.px(7),
            arrowsize=self.px(15),
            bordercolor="#bdcbdf",
            foreground=INK,
        )
        self.style.map(
            "TCombobox",
            fieldbackground=[("readonly", "white")],
            selectforeground=[("readonly", INK)],
            selectbackground=[("readonly", "white")],
        )
        root.option_add("*TCombobox*Listbox.font", self.font(14))
        self.make_widgets()
        if self.path.exists():
            try:
                self.saved = Setup.load(self.path)
            except ERRORS:
                self.problem = (
                    "Settings could not be read. Choose your devices and save again."
                )
        self.init_fields()
        self.scan()
        self.tick()
        if midi is mido:
            self.start_browser()

    def start_browser(self):
        from .browser import Browser

        self.browser = Browser(self)

    def browse(self):
        if self.browser is None:
            self.start_browser()
        self.browser.open()

    def rescan(self):
        self.scan(True)
        if self.browser:
            self.browser.refresh()

    def font(self, size, bold=False):
        return ("Segoe UI", -self.px(size), "bold" if bold else "normal")

    def text(self, parent, value, size=14, color=INK, bold=False):
        return tk.Label(
            parent,
            text=value,
            font=self.font(size, bold),
            fg=color,
            bg=parent["bg"],
            anchor="w",
            justify="left",
            padx=0,
            pady=0,
        )

    def button(self, parent, title, action, primary=False):
        return tk.Button(
            parent,
            text=title,
            command=action,
            cursor="hand2",
            font=self.font(14, True),
            bg=BLUE if primary else "#e0eafb",
            fg="white" if primary else "#164789",
            relief="flat",
            bd=0,
            activebackground="#c9dcfa",
            activeforeground=INK,
            padx=self.px(15),
            pady=self.px(8),
        )

    def field(self, parent, title, values, callback, width=20):
        frame = tk.Frame(parent, bg=parent["bg"])
        self.text(frame, title, 13, MUTED, True).pack(fill="x", pady=(0, self.px(5)))
        combo = ttk.Combobox(
            frame, values=values, width=width, state="readonly", font=self.font(15)
        )
        combo.pack(fill="x")
        combo.bind("<<ComboboxSelected>>", callback)
        combo.bind("<MouseWheel>", lambda e: "break")
        return frame, combo

    def make_widgets(self):
        p = self.px
        outer = tk.Frame(self.root, bg=BG)
        outer.pack(fill="both", expand=True, padx=p(28), pady=p(20))
        header = tk.Frame(outer, bg=BG)
        header.pack(fill="x")
        self.text(header, "Keys Copilot", 26, INK, True).pack(side="left")
        self.text(header, "  /  MIDI", 16, MUTED).pack(side="left", pady=(p(7), 0))
        self.button(header, "Browse sounds", self.browse, True).pack(side="right")
        self.button(header, "Rescan", self.rescan).pack(side="right", padx=p(8))
        self.status = self.text(header, "Scanning…", 14, BLUE, True)
        self.status.pack(side="right", padx=p(14))
        self.counts = self.text(header, "", 13, MUTED)
        self.counts.pack(side="right")
        setup = tk.Frame(outer, bg="white", padx=p(20), pady=p(15))
        setup.pack(fill="x", pady=(p(17), p(14)))
        columns = tk.Frame(setup, bg="white")
        columns.pack(fill="x")
        columns.columnconfigure((0, 1), weight=1, uniform="setup")
        f, self.device = self.field(
            columns, "1    Keyboard input", [], self.change_input
        )
        f.grid(row=0, column=0, sticky="ew", padx=(0, p(12)))
        f, self.sound = self.field(
            columns, "2    Sound source", SOURCES, self.change_source
        )
        f.grid(row=0, column=1, sticky="ew", padx=(p(12), 0))
        row = tk.Frame(setup, bg="white", height=p(67))
        row.pack(fill="x", pady=(p(12), 0))
        row.pack_propagate(False)
        self.size_frame, self.size = self.field(
            row, "Keyboard range", [], self.change_size, 15
        )
        self.size_frame.pack(side="left", anchor="nw")
        self.learn_btn = self.button(row, "Learn range", self.learn)
        self.learn_btn.pack(
            side="left", anchor="nw", padx=(p(8), p(20)), pady=(p(22), 0)
        )
        self.port_frame, self.port = self.field(
            row, "MIDI destination", [], self.change, 17
        )
        self.channel_frame, self.channel = self.field(
            row, "Channel", list(range(1, 17)), self.change, 5
        )
        self.family_frame, self.family = self.field(
            row, "Sound family", list(FAMILIES), self.change_family, 17
        )
        self.patch_frame, self.patch = self.field(
            row, "Instrument", [], self.change, 15
        )
        self.tone_btn = self.button(row, "Choose tone", self.browse)
        self.help = self.text(setup, "", 14, MUTED)
        self.help.configure(wraplength=p(722))
        self.help.pack(fill="x", pady=(p(4), p(10)))
        actions = tk.Frame(setup, bg="white")
        actions.pack(fill="x")
        self.apply_btn = self.button(actions, "Save & play", self.save, True)
        self.apply_btn.pack(side="right")
        self.note = self.text(actions, "", 13, BLUE, True)
        self.note.configure(wraplength=p(560))
        self.note.pack(side="left", fill="x", expand=True)
        board = tk.Frame(outer, bg=NAVY, padx=p(17), pady=p(12))
        board.pack(fill="both", expand=True)
        head = tk.Frame(board, bg=NAVY)
        head.pack(fill="x")
        self.readout = self.text(head, "Play a key", 15, "#90f0dd", True)
        self.readout.pack(side="left")
        self.sustain = self.text(head, "", 13, "#c7d5eb")
        self.sustain.pack(side="right")
        self.canvas = tk.Canvas(
            board, bg=NAVY, highlightthickness=0, height=p(150), cursor="hand2"
        )
        self.canvas.pack(fill="both", expand=True, pady=(p(5), 0))
        self.canvas.bind("<Configure>", self.draw)
        self.canvas.bind("<ButtonPress-1>", self.press)
        foot = tk.Frame(outer, bg=BG)
        foot.pack(fill="x", pady=(p(12), 0))
        self.text(
            foot, "Click a key to test  ·  Hold longer to grow the bar", 13, MUTED
        ).pack(side="left")
        self.button(foot, "Stop notes  ·  Esc", self.panic).pack(side="right")

    def init_fields(self):
        saved = self.saved or Setup()
        self.chosen = saved if saved.sound in (ROLAND, LIVE) else None
        self.layout = saved.layout
        self.device.set(saved.device or (AUTO if saved.auto_input else SCREEN))
        self.sound.set(saved.sound)
        self.port.set(saved.output or "")
        self.channel.set(str(saved.channel))
        self.patch.set(
            next((k for k, v in PATCHES.items() if v == saved.program), CURRENT)
        )
        if saved.sound == EXTERNAL and saved.program is not None:
            self.patch.set(str(saved.program))
        self.family.set(
            next(
                (
                    group
                    for group, names in FAMILIES.items()
                    if self.patch.get() in names
                ),
                QUICK,
            )
        )
        self.set_size()
        self.dirty = self.saved is None

    def set_size(self):
        self.sizes = {
            f"{count} keys · {label(low)}": Layout(low, count)
            for count, low in SIZES.items()
        }
        current = f"{self.layout.count} keys · {label(self.layout.lowest)}"
        self.sizes[current] = self.layout
        self.size.configure(values=list(self.sizes))
        self.size.set(current)
        self.session.engine.layout = self.layout
        self.draw()

    def change_size(self, event):
        self.layout = self.sizes[self.size.get()]
        self.set_size()
        self.change()

    def change(self, event=None):
        self.dirty = True
        self.problem = ""
        self.apply_btn.configure(text="Save & play", state="normal")
        self.message()

    def change_input(self, event):
        self.change()
        self.refresh(True)

    def change_source(self, event):
        self.change()
        self.chosen = None
        self.family.set(QUICK)
        self.port.set("")
        self.channel.set("1")
        if self.sound.get() == ROLAND:
            self.port.set(go_port(self.outputs) or "")
            self.channel.set("4")
        self.patch.set("Acoustic piano" if self.sound.get() == SYNTH else CURRENT)
        self.details()

    def change_family(self, event):
        choices = FAMILIES[self.family.get()]
        self.patch.configure(values=choices)
        if self.patch.get() not in choices:
            self.patch.set(choices[0])
        self.change()

    def details(self):
        sound = self.sound.get()
        p = self.px
        for f in [
            self.port_frame,
            self.channel_frame,
            self.family_frame,
            self.patch_frame,
            self.tone_btn,
        ]:
            f.pack_forget()
        if sound == SYNTH:
            self.family_frame.pack(side="left", anchor="nw")
        if sound in (LIVE, EXTERNAL, ROLAND):
            ports = [x for x in self.outputs if x != synth_port(self.outputs)]
            self.port.configure(values=ports)
            if sound == ROLAND and not self.port.get():
                self.port.set(go_port(ports) or "")
            if sound == EXTERNAL and not self.port.get() and len(ports) == 1:
                self.port.set(ports[0])
            self.port_frame.pack(side="left", anchor="nw", fill="x", expand=True)
            if sound == ROLAND:
                self.tone_btn.configure(
                    text=self.chosen.sound_name[:20] if self.chosen else "Choose tone"
                )
                self.tone_btn.pack(
                    side="left", anchor="nw", padx=(p(10), 0), pady=(p(20), 0)
                )
            else:
                self.channel_frame.pack(side="left", anchor="nw", padx=(p(10), 0))
        if sound in (SYNTH, EXTERNAL):
            self.patch.configure(
                values=FAMILIES[self.family.get()]
                if sound == SYNTH
                else [CURRENT, *range(128)]
            )
            self.patch_frame.pack(
                side="left",
                anchor="nw",
                padx=(p(10), 0),
                fill="x",
                expand=sound == SYNTH,
            )
        hint = {
            SYNTH: "Windows synth  ·  128 General MIDI programs in 16 families. Quick picks contains 8 favorites.",
            LOCAL: "Use the keyboard’s own sound. This app shows notes without sending MIDI back.",
            LIVE: "Pick a virtual MIDI port. In Live, set MIDI From to that port and channel, then set Monitor to In.",
            ROLAND: "GO:KEYS receives on channel 4. Choose its USB output. Turn Local Control off if notes double.",
            EXTERNAL: "Choose a synth or module. Keep its current patch or pick a MIDI program from 0 to 127.",
        }[sound]
        if sound == LIVE and self.chosen and self.chosen.sound_name:
            hint = f"Live  ·  {self.chosen.sound_name[:44]}  ·  Check the track input and Monitor In."
        if sound == ROLAND and not self.port["values"]:
            hint = "Connect a GO:KEYS 3 or 5 by USB. Browse sounds to explore its factory tones."
        if sound in (LIVE, EXTERNAL) and not self.port["values"]:
            hint = "No external output found. Connect a MIDI sound module or create a virtual MIDI port for Live."
        if sound == SYNTH and not synth_port(self.outputs):
            hint = "Windows synth unavailable. Select another sound source or use monitor only."
        self.help.configure(text=hint)

    def scan(self, manual=False):
        try:
            previous = (self.inputs, self.outputs)
            self.inputs = self.midi.get_input_names()
            self.outputs = self.midi.get_output_names()
            if (
                manual
                or previous != (self.inputs, self.outputs)
                or not hasattr(self, "started")
            ):
                if (
                    not hasattr(self, "started")
                    and not self.saved
                    and synth_port(self.outputs)
                ):
                    self.sound.set(SYNTH)
                    self.patch.set("Acoustic piano")
                self.started = True
                ni, no = len(self.inputs), len(self.outputs)
                self.counts.configure(
                    text=f"{ni} input{'s' if ni != 1 else ''}  ·  {no} output{'s' if no != 1 else ''}"
                )
                self.device.configure(values=[AUTO, *self.inputs, SCREEN])
                self.details()
                if self.browser:
                    self.browser.ports_changed()
            if not self.audition.playing:
                self.refresh(manual)
        except ERRORS as exc:
            self.problem = f"Check your MIDI device and rescan. {exc}"
            self.message()
        if not manual:
            self.root.after(1800, self.scan)

    def refresh(self, force=False):
        current = self.device.get()
        if current == AUTO and len(self.inputs) == 1:
            current = self.inputs[0]
            self.device.set(current)
        matched = resolve(current, self.inputs)
        if matched and matched != current:
            current = matched
            self.device.set(matched)
        resolved_output = resolve(self.port.get(), self.outputs)
        if resolved_output:
            self.port.set(resolved_output)
        device = None if current in (AUTO, SCREEN) else current
        cfg = (
            replace(self.saved, device=device)
            if self.saved and not self.dirty
            else Setup(device, self.layout)
        )
        if (
            self.dirty
            and self.session.active
            and self.session.active[0].device == device
            and not force
        ):
            cfg = self.session.active[0]
        elif self.dirty and self.saved and self.saved.device == device:
            cfg = self.saved
        if current == AUTO and len(self.inputs) > 1:
            cfg = Setup(None, self.layout)
        self.session.apply(cfg, self.inputs, self.outputs, force)
        self.session.engine.layout = self.layout
        if (
            self.saved
            and not self.dirty
            and self.session.input
            and not self.session.issue
            and not self.saved.device
        ):
            self.dirty = True
            cfg.save(self.path)
            self.saved = cfg
            self.dirty = False
        self.status.configure(
            text="Connected"
            if self.session.input
            else "On-screen"
            if current == SCREEN
            else "Select input"
            if self.inputs
            else "No input",
            fg="#117454" if self.session.input else MUTED,
        )
        self.learn_btn.configure(state="normal" if self.session.input else "disabled")
        self.message()

    def keyboard(self):
        current = self.device.get()
        if current == AUTO and len(self.inputs) > 1:
            raise ValueError("Choose one keyboard from the list.")
        device = None if current in (SCREEN, AUTO) else current
        if device and not resolve(device, self.inputs):
            raise ValueError("Reconnect this keyboard or select another input.")
        return Setup(device, self.layout, auto_input=current != SCREEN)

    def read_setup(self):
        keyboard = self.keyboard()
        sound = self.sound.get()
        if sound == ROLAND:
            if not self.chosen or self.chosen.sound != ROLAND:
                raise ValueError("Choose a GO:KEYS tone in Browse sounds.")
            return with_input(
                replace(self.chosen, output=resolve(self.port.get(), self.outputs)),
                keyboard,
            )
        output, program, channel = None, None, 1
        if sound == SYNTH:
            output = synth_port(self.outputs)
            program = PATCHES[self.patch.get()]
        if sound in (LIVE, EXTERNAL):
            channel = int(self.channel.get())
            output = resolve(self.port.get(), self.outputs)
            if not output:
                raise ValueError("Choose a connected MIDI destination.")
            if sound == EXTERNAL and self.patch.get() != CURRENT:
                program = int(self.patch.get())
        return Setup(
            keyboard.device,
            self.layout,
            sound,
            output,
            channel,
            program,
            auto_input=keyboard.auto_input,
            sound_name=self.chosen.sound_name
            if sound == LIVE
            and self.chosen
            and self.port.get() == self.chosen.output
            and channel == self.chosen.channel
            else "",
        )

    def commit(self, cfg):
        before = self.session.active
        try:
            self.session.apply(cfg, self.inputs, self.outputs, True)
            if self.session.issue:
                raise ValueError(self.session.issue)
            cfg.save(self.path)
        except ERRORS:
            if before:
                self.session.apply(before[0], self.inputs, self.outputs, True)
            else:
                self.session.close()
            raise
        self.saved = cfg
        self.dirty = False
        self.problem = ""
        self.learn_btn.configure(text="Learn range")

    def choose(self, selection):
        self.commit(with_input(selection, self.keyboard()))
        self.init_fields()
        self.details()
        self.refresh()

    def confirm_output(self, config, parent):
        if (
            config.sound != ROLAND
            or go_port([config.output])
            or config.output in self.confirmed_ports
        ):
            return True
        if (
            self.saved
            and self.saved.sound == ROLAND
            and resolve(self.saved.output, [config.output])
        ):
            return True
        if not messagebox.askyesno(
            "Confirm Roland model",
            f"Is {config.output} your GO:KEYS 3 or 5? Preview and playback change the keyboard’s tone on channel 4.",
            parent=parent,
        ):
            return False
        self.confirmed_ports.add(config.output)
        return True

    def save(self):
        try:
            config = self.read_setup()
            if self.confirm_output(config, self.root):
                self.commit(config)
        except ERRORS as exc:
            self.problem = str(exc)
        self.message()

    def message(self):
        err = self.problem or self.session.issue or self.session.engine.error
        if self.session.endpoints is not None:
            msg = (
                "Now play the highest key."
                if self.session.endpoints
                else "Play the lowest key on your keyboard."
            )
        elif err:
            msg = err
        elif self.device.get() == AUTO and len(self.inputs) > 1:
            msg = "Several MIDI ports found. Choose your keyboard above."
        elif self.dirty:
            msg = "Save to use this sound and remember your setup."
        elif self.device.get() == SCREEN:
            msg = "Setup saved. Click a key below to play."
        elif not self.session.input:
            msg = "Setup saved. Try the on-screen keys or connect a keyboard."
        else:
            msg = "Ready to play. Your setup is saved."
        self.note.configure(text=msg, fg="#9a4519" if err else BLUE)
        self.apply_btn.configure(
            text="Save & play" if self.dirty or err else "Saved",
            bg=BLUE if self.dirty or err else "#dcf6ec",
            disabledforeground="#106546",
            state="normal" if self.dirty or err else "disabled",
        )

    def learn(self):
        if self.session.endpoints is not None:
            self.session.endpoints = None
            self.learn_btn.configure(text="Learn range")
        else:
            self.panic()
            self.session.learn()
            self.learn_btn.configure(text="Cancel")
        self.message()

    def panic(self, event=None):
        self.release()
        try:
            engine = self.session.engine
            with engine.lock:
                route = engine.route
                engine.select("monitor")
                engine.down.clear()
                engine.pedals.clear()
                engine.select(route)
        except ERRORS as exc:
            self.problem = str(exc)
        self.message()

    def press(self, event):
        if self.session.endpoints is not None:
            return
        self.release()
        for x, y, right, bottom, note in reversed(self.regions):
            if x <= event.x < right and y <= event.y < bottom:
                self.mouse_note = note
                self.session.engine.receive(
                    mido.Message("note_on", note=note, velocity=84, channel=15)
                )
                break

    def release(self, event=None):
        if self.mouse_note is not None:
            self.session.engine.receive(
                mido.Message("note_off", note=self.mouse_note, channel=15)
            )
            self.mouse_note = None

    def draw(self, event=None):
        if not hasattr(self, "layout"):
            return
        c = self.canvas
        w, h = c.winfo_width(), c.winfo_height()
        if w < 8 or h < 8:
            return
        c.delete("all")
        self.regions = []
        rows = self.layout.keys()
        span = rows[-1]["center_mm"] + rows[-1]["width_mm"] / 2
        self.top = int(h * 0.35)
        self.items = {}
        for row in sorted(rows, key=lambda r: r["black"]):
            mid = w * row["center_mm"] / span
            width = w * row["width_mm"] / span
            x, right = mid - width / 2, mid + width / 2
            bottom = (
                self.top + (h - self.top) * row["depth_mm"] / self.layout.white_depth_mm
            )
            n = row["note"]
            color = "#101e36" if row["black"] else "#f6f9ff"
            key = c.create_rectangle(
                x, self.top, right, bottom, fill=color, outline=NAVY
            )
            if n % 12 == 0 and width > self.px(15):
                c.create_text(
                    mid,
                    bottom - self.px(12),
                    text=row["name"],
                    fill="#284160",
                    font=self.font(11, True),
                )
            bar = c.create_rectangle(x, 0, right, 0, width=0, state="hidden")
            self.items[n] = (key, bar, color, x, right)
            self.regions.append((x, self.top, right, bottom, n))
        self.last_frame = None

    def tick(self):
        if self.session.learned:
            self.layout = self.session.learned
            self.session.learned = None
            self.set_size()
            self.change()
        if self.session.endpoints is not None or self.session.engine.error:
            self.message()
        elif self.learn_btn["text"] == "Cancel":
            self.learn_btn.configure(text="Learn range")
        state = self.session.engine.state()
        held = {n["note"]: n for n in state["held"]}
        frame = (held, state["recent"][-1:])
        if hasattr(self, "items") and frame != self.last_frame:
            for pitch, (key, bar, color, x, right) in self.items.items():
                if pitch in held:
                    note = held[pitch]
                    v = note["velocity"] / 127
                    fill = f"#{int(67 + 62 * v):02x}{int(140 + 107 * v):02x}{int(251 - 36 * v):02x}"
                    self.canvas.itemconfigure(key, fill=fill)
                    self.canvas.itemconfigure(bar, fill=fill, state="normal")
                    self.canvas.coords(
                        bar,
                        x + 1,
                        max(1, self.top * (0.94 - note["duration_ms"] / 3000)),
                        right - 1,
                        self.top - 2,
                    )
                else:
                    self.canvas.itemconfigure(key, fill=color)
                    self.canvas.itemconfigure(bar, state="hidden")
            self.last_frame = frame
            notes = list(held.values()) or state["recent"][-1:]
            if notes:
                n = notes[-1]
                names = "  ".join(o["name"] for o in notes[:6])
                self.readout.configure(
                    text=f"{names}    ·    Velocity {n['velocity']}    ·    {n['duration_ms']} ms"
                    + ("    ·    Outside range" if not n["visible"] else "")
                )
            else:
                self.readout.configure(text="Play a key")
        self.sustain.configure(text="Sustain on" if state["sustain"] else "Sustain off")
        self.root.after(33, self.tick)

    def exit(self):
        try:
            if self.browser:
                self.browser.shutdown()
            self.session.close()
        finally:
            self.root.destroy()


def main():
    root = tk.Tk()
    Desktop(root)
    root.mainloop()


if __name__ == "__main__":
    main()
