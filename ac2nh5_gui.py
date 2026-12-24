"""AC2NH5 window: drag an Assetto Corsa track (folder or .zip / .7z / .rar) in, check the settings, Convert, then Install into
NASCAR Heat 5 (game closed). Each step runs ac2nh5.py in its own process.
"""
import os, sys, glob, signal, datetime
from PySide6.QtCore import Qt, QProcess, QTimer
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import (QApplication, QCheckBox, QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout, QFormLayout, QLineEdit,
                               QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QFileDialog, QMessageBox, QGroupBox,
                               QListWidget, QListWidgetItem, QSplitter, QGridLayout, QTabWidget)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ac_source                                                   # noqa: E402
import paths                                                       # noqa: E402
import nh5_tracks                                                  # noqa: E402


def end_process(proc):
    """a step and its own children"""
    pid = int(proc.processId())
    try:
        if pid <= 0:                                              # still starting: killpg(0) would end this window too
            proc.kill()
        elif paths.WINDOWS:
            paths.run(["taskkill", "/F", "/T", "/PID", str(pid)])
        else:
            os.killpg(pid, signal.SIGKILL)
    except Exception:
        proc.kill()


class Drop(QLabel):
    def __init__(self, on_drop):
        super().__init__("Drop an Assetto Corsa track here\n(its folder, or a .zip / .7z / .rar)")
        self.on_drop = on_drop
        self.setAlignment(Qt.AlignCenter); self.setAcceptDrops(True); self.setMinimumHeight(110)
        self._style(False)

    def _style(self, hot):
        self.setStyleSheet("QLabel{border:3px dashed %s;border-radius:12px;font-size:15px;padding:12px;%s}"
                           % (("#3d9be9", "background:rgba(61,155,233,40);") if hot else ("#888", "")))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction(); self._style(True)

    def dragLeaveEvent(self, e):
        self._style(False)

    def dropEvent(self, e):
        self._style(False)
        dropped = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if dropped:
            self.on_drop(dropped[0])


class Main(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("AC → NASCAR Heat 5 Track Converter")
        self.resize(1050, 820)
        self.st = paths.settings()
        self.other_busy = lambda: False
        self.proc = None; self.queue = []; self.cur_cfg = None; self.src = None; self.lays = []

        top = QVBoxLayout(self)
        self.drop = Drop(self.load_path)
        top.addWidget(self.drop)
        row = QHBoxLayout()
        for txt, fn in (("Open folder…", self.pick_folder), ("Open archive…", self.pick_archive)):
            b = QPushButton(txt); b.clicked.connect(fn); row.addWidget(b)
        row.addStretch(1)
        self.b_from = QPushButton("Use shared settings…"); self.b_from.clicked.connect(self.use_shared)
        self.b_from.setToolTip("settings someone shared for this same track (a .ac2nh5.json file): open the track first")
        self.b_share = QPushButton("Share settings…"); self.b_share.clicked.connect(self.share)
        self.b_share.setToolTip("save this converted track's settings as a file for someone with the same Assetto Corsa track")
        row.addWidget(self.b_from); row.addWidget(self.b_share)
        top.addLayout(row)

        split = QSplitter(Qt.Horizontal); top.addWidget(split, 1)
        # left: tracks in the AC install + already converted ones
        left = QWidget(); lv = QVBoxLayout(left); lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(QLabel("<b>Tracks in Assetto Corsa</b> (double-click)"))
        self.ac_list = QListWidget(); self.ac_list.itemDoubleClicked.connect(lambda it: self.load_path(it.data(Qt.UserRole)))
        lv.addWidget(self.ac_list, 2)
        self.ac_dir = QLineEdit(paths.ac_tracks()); self.ac_dir.setReadOnly("AC_DIR" in os.environ); self.ac_dir.editingFinished.connect(self.fill_ac)
        lv.addWidget(self.ac_dir)
        lv.addWidget(QLabel("<b>NASCAR Heat 5 folder</b>"))
        self.game_dir = QLineEdit(paths.game()); self.game_dir.setReadOnly("NH5_DIR" in os.environ); self.game_dir.editingFinished.connect(self.set_game)
        lv.addWidget(self.game_dir)
        lv.addWidget(QLabel("<b>Converted tracks</b> (click to select)"))
        self.done_list = QListWidget(); self.done_list.itemClicked.connect(lambda it: self.select_done(it.data(Qt.UserRole)))
        lv.addWidget(self.done_list, 1)
        split.addWidget(left)

        # right: settings + actions + log
        right = QWidget(); rv = QVBoxLayout(right); rv.setContentsMargins(0, 0, 0, 0)
        g = QGroupBox("Track settings"); f = QFormLayout(g)
        self.srcl = QLabel("-"); self.srcl.setWordWrap(True); f.addRow("Source", self.srcl)
        self.lay = QComboBox(); self.lay.currentIndexChanged.connect(self.layout_changed); f.addRow("Layout", self.lay)
        self.probs = QLabel(""); self.probs.setWordWrap(True); self.probs.setStyleSheet("color:#d9822b"); f.addRow("", self.probs)
        self.name = QLineEdit(); f.addRow("Name", self.name)
        self.short = QLineEdit(); f.addRow("Short name", self.short)
        self.loc = QLineEdit(); f.addRow("Location", self.loc)
        self.key = QLineEdit(); self.key.setToolTip("file name of the track in the game (letters / digits)"); f.addRow("Key", self.key)
        self.stalls = QSpinBox(); self.stalls.setRange(1, 40)
        self.stalls.setToolTip("pit stalls (AC pit boxes, max 40). Under 40 caps the field - needs H5 Track Extras"); f.addRow("Pit stalls", self.stalls)
        self.pace = QDoubleSpinBox(); self.pace.setRange(0.8, 1.2); self.pace.setSingleStep(0.01); self.pace.setDecimals(2)
        self.pace.setToolTip("AI lap time multiplier: 0.96 = 4 % faster"); f.addRow("AI lap time ×", self.pace)
        self.limits = QCheckBox("penalty for cutting the course")
        self.limits.setToolTip("reads which surfaces Assetto Corsa counts as track and puts Heat 5's own course penalty where a short cut saves distance.\n"
                               "The car is slowed to a stop for 2 seconds. Running wide is free. Convert again after changing this")
        f.addRow("Track limits", self.limits)
        grid = QGridLayout(); grid.addWidget(QLabel("Race name"), 0, 1); grid.addWidget(QLabel("Laps"), 0, 2); grid.addWidget(QLabel("Lap time s (blank = AC AI)"), 0, 3)
        self.ev = {}
        for i, (s, label) in enumerate(ac_source.SERIES, 1):
            n = QLineEdit(); l = QSpinBox(); l.setRange(5, 999); t = QLineEdit(); t.setPlaceholderText("auto")
            grid.addWidget(QLabel(label), i, 0); grid.addWidget(n, i, 1); grid.addWidget(l, i, 2); grid.addWidget(t, i, 3)
            self.ev[s] = (n, l, t)
        f.addRow("Races", grid)
        rv.addWidget(g)

        act = QHBoxLayout()
        self.b_conv = QPushButton("Convert"); self.b_conv.clicked.connect(self.convert)
        self.b_inst = QPushButton("Install in NH5"); self.b_inst.clicked.connect(lambda: self.run_steps(["install"]))
        self.b_uninst = QPushButton("Uninstall"); self.b_uninst.clicked.connect(lambda: self.run_steps(["uninstall"]))
        self.b_stop = QPushButton("Stop"); self.b_stop.clicked.connect(self.stop)
        for b in (self.b_conv, self.b_inst, self.b_uninst, self.b_stop):
            act.addWidget(b)
        rv.addLayout(act)
        self.status = QLabel("Drop a track to start."); self.status.setWordWrap(True); rv.addWidget(self.status)
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setFont(QFont("monospace", 9)); rv.addWidget(self.log, 1)
        split.addWidget(right); split.setSizes([300, 750])

        self.fill_ac(); self.fill_done(); self.update_buttons()
        self.timer = QTimer(self); self.timer.timeout.connect(self.update_buttons); self.timer.start(3000)

    # ------------------------------------------------------------------ sources
    def fill_ac(self):
        self.ac_list.clear(); d = self.ac_dir.text().strip()
        if d != paths.ac_tracks():
            self.st["ac_tracks"] = d; self.save_st()
        if not os.path.isdir(d):
            it = QListWidgetItem("(folder not found - Assetto Corsa not installed yet?)"); it.setFlags(Qt.NoItemFlags); self.ac_list.addItem(it); return
        try:
            names = sorted(os.listdir(d), key=str.lower)
        except OSError as e:
            it = QListWidgetItem(f"(cannot read the folder: {e})"); it.setFlags(Qt.NoItemFlags); self.ac_list.addItem(it); return
        for n in names:
            p = os.path.join(d, n)
            if os.path.isdir(p):
                ui = ac_source.read_json(os.path.join(p, "ui", "ui_track.json"))
                if not ui:
                    sub = sorted(glob.glob(os.path.join(p, "ui", "*", "ui_track.json")))
                    ui = ac_source.read_json(sub[0]) if sub else {}
                it = QListWidgetItem(f"{ui.get('name') or n}   [{n}]"); it.setData(Qt.UserRole, p); self.ac_list.addItem(it)

    def set_game(self):
        d = self.game_dir.text().strip()
        if d != paths.game():
            self.st["nh5_dir"] = d; self.save_st(); self.game_dir.setText(paths.game()); self.fill_done(); self.update_buttons()
        if not os.path.isfile(os.path.join(paths.tracks(), "roadamerica.sab")):
            self.say("That is not the NASCAR Heat 5 folder (NASCARHeat5_Data/.../Tracks/roadamerica.sab is missing).")

    def fill_done(self):
        self.done_list.clear()
        for p in sorted(glob.glob(os.path.join(ac_source.TRACKS_CFG, "*.json"))):
            try:
                c = ac_source.read_config(p)
            except Exception as e:
                it = QListWidgetItem(f"{os.path.basename(p)}   - {e}"); it.setFlags(Qt.NoItemFlags); self.done_list.addItem(it); continue
            inst = os.path.exists(os.path.join(paths.game(), "H5TrackLoader", f"{c['key']}_install.txt"))
            built = os.path.isfile(os.path.join(os.path.expanduser(c["cache"]), "package", c["package"], "manifest.json"))
            it = QListWidgetItem(f"{c.get('name', c['key'])}   - {'installed' if inst else 'built' if built else 'not built'}")
            it.setData(Qt.UserRole, p); self.done_list.addItem(it)

    def pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Assetto Corsa track folder", self.st.get("last_dir", os.path.expanduser("~")))
        if d:
            self.load_path(d)

    def pick_archive(self):
        p, _ = QFileDialog.getOpenFileName(self, "Track archive", self.st.get("last_dir", os.path.expanduser("~/Downloads")),
                                           "Archives (*.zip *.7z *.rar *.tar *.gz *.tgz *.xz *.bz2)")
        if p:
            self.load_path(p)

    def use_shared(self, path=None):
        if self.busy():
            return self.say("Busy - wait for the current step or press Stop.")
        if not self.src or not os.path.isdir(self.src):
            return self.say("Open your copy of the track first (drop its folder or archive), then load the shared settings.")
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Shared track settings", self.st.get("last_dir", os.path.expanduser("~/Downloads")),
                                                  "AC2NH5 settings (*.ac2nh5.json *.json)")
        if not path:
            return
        import ac_share
        i = self.lay.currentIndex(); lay = self.lays[i]["layout"] if 0 <= i < len(self.lays) else None
        try:
            out = ac_share.make_config(path, self.src, lay, log=self.add_log)
        except SystemExit as e:
            return self.say(f"Shared settings not used: {e}")
        except Exception as e:
            return self.say(f"Could not read the shared settings: {e}")
        self.fill_done(); self.select_done(out)
        self.say(f"Shared settings loaded into {os.path.basename(out)} - see the log for warnings, then Convert.")

    def share(self):
        if self.busy() or not self.cur_cfg:
            return self.say("Select a converted track first.")
        path = ac_source.config_path(self.cur_cfg["key"])
        if not os.path.exists(path):
            return self.say("Convert the track first: only saved settings can be shared.")
        out, _ = QFileDialog.getSaveFileName(self, "Save shared settings", os.path.join(self.st.get("last_dir", os.path.expanduser("~")),
                                             self.cur_cfg["key"] + ".ac2nh5.json"), "AC2NH5 settings (*.ac2nh5.json)")
        if not out:
            return
        import ac_share
        try:
            out = ac_share.export(ac_source.read_config(path), out)
        except SystemExit as e:
            return self.say(f"Not shared: {e}")
        self.say(f"Saved {out}. Send it to someone with the same Assetto Corsa track: they open the track, then 'Use shared settings…'.")

    def load_path(self, p):
        if self.busy():
            return self.say("Busy - wait for the current step or press Stop.")
        if p.lower().endswith(".json"):
            return self.use_shared(p)
        self.st["last_dir"] = os.path.dirname(p.rstrip("/\\")); self.save_st()
        top = p
        if os.path.isfile(p):
            if not p.lower().endswith(ac_source.ARCHIVES):
                return self.say(f"Not a folder or archive: {p}")
            base = os.path.splitext(os.path.basename(p))[0]
            dest = os.path.join(paths.cache_root(), "src", f"{ac_source.slug(base)}-{datetime.datetime.now():%Y%m%d-%H%M%S}-{os.urandom(2).hex()}")
            self.say(f"Unpacking {os.path.basename(p)} …"); self.drop.setEnabled(False); QApplication.processEvents()
            try:
                ac_source.unpack(p, dest, self.add_log)
            except Exception as e:
                return self.say(f"Could not unpack: {e}")
            finally:
                self.drop.setEnabled(True)
            top = dest
        found = ac_source.find_tracks(top)
        if not found:
            return self.say("No Assetto Corsa track found there (needs .kn5 files and ai/fast_lane.ai).")
        if len(found) > 1:
            self.add_log("Tracks found:\n  " + "\n  ".join(found) + f"\nusing the first one: {found[0]}")
        self.open_track(found[0])

    def open_track(self, src):
        self.src = src; self.lays = ac_source.layouts(src)
        self.srcl.setText(src)
        if not self.lays:
            self.cur_cfg = None; self.lay.clear(); self.probs.setText(""); self.update_buttons()
            return self.say("No layout with ai/fast_lane.ai found in that track.")
        self.lay.blockSignals(True); self.lay.clear()
        for L in self.lays:
            self.lay.addItem((L["layout"] or "(main)") + ("" if L["ok"] else "  - cannot convert"))
        self.lay.blockSignals(False)
        best = next((i for i, L in enumerate(self.lays) if L["ok"]), 0)
        self.lay.setCurrentIndex(best); self.layout_changed(best)

    def layout_changed(self, i):
        if self.busy() or not self.src or i < 0 or i >= len(self.lays):
            return
        L = self.lays[i]
        self.probs.setText("; ".join(L["problems"]))
        cfg = ac_source.default_config(self.src, L["layout"], L["ui"])
        old = ac_source.config_path(cfg["key"])
        if os.path.exists(old):                                    # converted before: keep its settings
            try:
                o = ac_source.read_config(old)
                if os.path.realpath(os.path.expanduser(o.get("src", ""))) == os.path.realpath(self.src) and o.get("layout", "") == L["layout"]:
                    cfg.update(o); cfg["src"] = self.src; cfg["cache"] = os.path.expanduser(o["cache"])
            except Exception:
                pass
        self.cur_cfg = cfg; self.show_cfg(cfg)
        self.say(f"{cfg['name']} ({L['layout'] or 'main layout'}) - check the settings, then Convert." if L["ok"]
                 else "This layout cannot be converted: " + "; ".join(L["problems"]))
        self.update_buttons()

    def show_cfg(self, c):
        try:
            self._show_cfg(c)
        except Exception as e:
            self.say(f"Some saved settings could not be read ({e}) - check the form.")

    def _show_cfg(self, c):
        self.name.setText(c["name"]); self.short.setText(c.get("short_name", c["name"])); self.loc.setText(c.get("location", ""))
        self.key.setText(c["key"]); self.stalls.setValue(int(c.get("stalls", 40))); self.pace.setValue(float(c.get("ai_pace", 1.0)))
        self.limits.setChecked(bool(c.get("track_limits")))
        lap = c.get("lap", {})
        for s, (n, l, t) in self.ev.items():
            e = c.get("events", {}).get(s, ["", 50, ""])
            n.setText(e[0]); l.setValue(int(e[1]))
            lk = {"Cup": "cup", "Xfinity17": "xfinity", "Truck17": "truck"}[s]
            t.setText(str(lap[lk]) if lk in lap else "")

    def select_done(self, path):
        if self.busy():
            return
        try:
            c = ac_source.read_config(path)
        except Exception as e:
            return self.say(f"Cannot read {os.path.basename(path)}: {e}")
        self.src = c["src"]; self.srcl.setText(c["src"])
        # only the saved layout (the combo shows one entry, so self.lays must match it)
        self.lays = [L for L in (ac_source.layouts(c["src"]) if os.path.isdir(c["src"]) else []) if L["layout"] == c.get("layout", "")]
        self.lay.blockSignals(True); self.lay.clear()
        self.lay.addItem(c.get("layout") or "(main)"); self.lay.blockSignals(False)
        self.probs.setText("" if os.path.isdir(c["src"]) else "source folder is gone - Install / Uninstall still work")
        self.cur_cfg = c; self.show_cfg(c); self.update_buttons()
        self.say(f"{c['name']} selected.")

    # ------------------------------------------------------------------ config + steps
    def gather(self):
        c = dict(self.cur_cfg)
        key = ac_source.slug(self.key.text())
        if key != c["key"]:
            c["key"] = key; c["cache"] = paths.cache(key); c["package"] = ac_source.camel(key) + "_Heat5"
        c["name"] = self.name.text().strip() or c["name"]; c["full_name"] = c["name"]
        c["short_name"] = self.short.text().strip() or c["name"]; c["location"] = self.loc.text().strip()
        c["stalls"] = self.stalls.value()
        if c["stalls"] < 40:
            c["max_cars"] = c["stalls"]
        else:
            c.pop("max_cars", None)
        c["ai_pace"] = round(self.pace.value(), 3)
        if self.limits.isChecked():
            c["track_limits"] = c.get("track_limits") or True          # keeps {"off": ...} from a hand-edited config
        else:
            c.pop("track_limits", None)
        ev, lap = {}, {}
        for s, (n, l, t) in self.ev.items():
            laps = l.value(); ev[s] = [n.text().strip() or c["name"], laps, f"{int(round(laps * .35))} {int(round(laps * .7))} 0"]
            if t.text().strip():
                try:
                    v = float(t.text().replace(",", "."))
                    if not 5 < v < 3600:
                        raise ValueError
                except ValueError:
                    raise ValueError(f"lap time '{t.text()}' is not a number of seconds") from None
                lap[{"Cup": "cup", "Xfinity17": "xfinity", "Truck17": "truck"}[s]] = v
        c["events"] = ev
        if lap:
            c["lap"] = lap
        else:
            c.pop("lap", None)
        return c

    def convert(self):
        if not self.cur_cfg or self.busy():
            return
        if self.other_busy():
            return self.say("The other tab is still converting a track: one at a time.")
        if paths.game_running():
            return self.say("Close NASCAR Heat 5 first - the build needs ~8 GB of memory.")
        try:
            c = self.gather()
        except ValueError as e:
            return self.say(str(e))
        taken = {os.path.splitext(f)[0] for f in os.listdir(paths.tracks()) if f.endswith(".sab")} if os.path.isdir(paths.tracks()) else set()
        own = os.path.exists(os.path.join(paths.game(), "H5TrackLoader", f"{c['key']}_install.txt"))
        if c["key"] in taken and not own:
            return self.say(f"Key '{c['key']}' is already a track in the game - pick another key.")
        old = ac_source.config_path(c["key"])
        if os.path.exists(old):
            try:
                o = ac_source.read_config(old)
            except Exception:
                return self.say(f"{old} exists but cannot be read - pick another key.")
            if os.path.realpath(os.path.expanduser(o.get("src", ""))) != os.path.realpath(c["src"]) or o.get("layout", "") != c["layout"]:
                if os.path.isdir(os.path.expanduser(o.get("src", ""))) or os.path.exists(os.path.join(paths.game(), "H5TrackLoader", f"{c['key']}_install.txt")):
                    return self.say(f"Key '{c['key']}' is already used by {o.get('name', 'another converted track')} - pick another key.")
        self.cur_cfg = c; path = ac_source.save_config(c); self.fill_done()
        self.add_log(f"config written: {path}")
        self.run_steps(["extract", "build", "package"])

    def run_steps(self, steps):
        if not self.cur_cfg or self.busy():
            return
        if steps[0] in ("install", "uninstall") and paths.game_running():
            return self.say("Close NASCAR Heat 5 first.")
        if steps[0] == "uninstall" and QMessageBox.question(self, "Uninstall", f"Remove {self.cur_cfg['name']} from the game?") != QMessageBox.Yes:
            return
        self.queue = list(steps); self.next_step()

    def next_step(self):
        if not self.queue:
            self.proc = None; self.fill_done(); self.update_buttons(); return
        step = self.queue.pop(0); c = self.cur_cfg
        cpath = ac_source.config_path(c["key"])
        os.makedirs(c["cache"], exist_ok=True)
        if getattr(self, "logf", None):
            self.logf.close()
        self.logf = open(os.path.join(c["cache"], "converter.log"), "a", encoding="utf-8")
        msg = {"extract": "1/3 Reading the AC track…", "build": "2/3 Building the Heat 5 scene (~15 min, ~8 GB)…",
               "package": "3/3 Packaging…", "install": "Installing…", "uninstall": "Uninstalling…"}[step]
        self.say(msg); self.add_log(f"\n=== {step} {c['key']}  {datetime.datetime.now():%H:%M:%S}")
        self.cur_step = step
        self.stopped = False
        p = self.proc = QProcess(self); p.setProcessChannelMode(QProcess.MergedChannels); p.setWorkingDirectory(c["cache"])
        p.readyReadStandardOutput.connect(lambda p=p: self.add_log(bytes(p.readAllStandardOutput()).decode(errors="replace").replace("\r", "").rstrip("\n")))
        p.finished.connect(lambda code, st, p=p: self.step_done(p, code, st))
        p.errorOccurred.connect(lambda err, p=p: err == QProcess.FailedToStart and self.step_done(p, -1, None))
        # --group: the step and its own children (ac_build) form one process group, so Stop ends all of them
        cmd = paths.worker("ac2nh5.py", step, cpath, "--group")
        p.start(cmd[0], cmd[1:])
        self.update_buttons()

    def step_done(self, p, code, status):
        if p is not self.proc:
            return
        self.add_log(bytes(p.readAllStandardOutput()).decode(errors="replace").replace("\r", "").rstrip("\n"))
        step = self.cur_step
        if self.stopped:
            self.queue = []; self.proc = None; self.say(f"Stopped during {step}."); self.fill_done(); self.update_buttons(); return
        if code != 0 or status == QProcess.CrashExit:
            self.queue = []; self.proc = None
            self.say(f"{step} failed (exit {code}) - see the log. Common causes: encrypted .kn5, no AI line, out of memory.")
            self.fill_done(); self.update_buttons(); return
        if step == "extract":                                          # it may have lowered stalls / max_cars (no room for 40)
            try:
                self.cur_cfg = ac_source.read_config(ac_source.config_path(self.cur_cfg["key"])); self.stalls.setValue(int(self.cur_cfg.get("stalls", 40)))
            except (OSError, ValueError):
                pass
        if not self.queue:
            done = {"package": "Converted. Press 'Install in NH5' (game closed). It shows in the Cup, Xfinity and Truck track lists"
                               + (f"; {self.cur_cfg['stalls']} stalls need H5 Track Extras." if self.cur_cfg.get("max_cars") else "."),
                    "install": "Installed - start NASCAR Heat 5 and look for it in the track lists.",
                    "uninstall": "Uninstalled."}
            self.say(done.get(step, "Done."))
        self.next_step()

    def stop(self):
        if self.busy():
            self.queue = []; self.stopped = True
            end_process(self.proc)

    def busy(self):
        return self.proc is not None and self.proc.state() != QProcess.NotRunning

    # ------------------------------------------------------------------ ui helpers
    def update_buttons(self):
        b = self.busy(); g = paths.game_running(); c = self.cur_cfg
        for wdg in (self.drop, self.lay, self.name, self.short, self.loc, self.key, self.stalls, self.pace, self.ac_list, self.done_list):
            wdg.setEnabled(not b)
        for n, l, t in self.ev.values():
            n.setEnabled(not b); l.setEnabled(not b); t.setEnabled(not b)
        if c and not all(k in c for k in ("key", "cache", "package")):
            c = None
        ok_lay = bool(self.lays) and 0 <= self.lay.currentIndex() < len(self.lays) and self.lays[self.lay.currentIndex()]["ok"]
        built = bool(c) and os.path.isfile(os.path.join(c["cache"], "package", c["package"], "manifest.json"))
        inst = bool(c) and os.path.exists(os.path.join(paths.game(), "H5TrackLoader", f"{c['key']}_install.txt"))
        self.b_conv.setEnabled(not b and not g and bool(c) and ok_lay)
        self.b_inst.setEnabled(not b and not g and built)
        self.b_uninst.setEnabled(not b and not g and inst)
        self.b_stop.setEnabled(b)
        self.b_inst.setText("Reinstall in NH5" if inst else "Install in NH5")
        self.setWindowTitle("AC → NASCAR Heat 5 Track Converter" + ("   (game running - convert / install locked)" if g else ""))

    def say(self, t):
        self.status.setText(t); self.add_log("> " + t)

    def add_log(self, t):
        if not t:
            return
        self.log.appendPlainText(t); self.log.moveCursor(QTextCursor.End)
        f = getattr(self, "logf", None)
        if f and not f.closed:
            f.write(t + "\n"); f.flush()

    def save_st(self):
        paths.save_settings(self.st)

    def finish(self):
        self.stop()
        if self.proc:
            self.proc.waitForFinished(5000)
        if getattr(self, "logf", None):
            self.logf.close()


class ToAC(QWidget):
    """the other way round: one of Heat 5's own tracks into Assetto Corsa"""
    def __init__(self):
        super().__init__()
        self.proc = None; self.step = ""; self.stopped = False
        top = QVBoxLayout(self)
        info = QLabel("Pick one of NASCAR Heat 5's own tracks and press <b>Convert</b>. It takes about 3 minutes. You get a <b>Day</b> and a <b>Night</b> layout. "
                      f"For a night race, pick the Night layout and the weather “{nh5_tracks.WEATHER_NAME}”.<br>The result is for you only: it contains parts of NASCAR Heat 5, so don't share it.")
        info.setWordWrap(True); top.addWidget(info)
        self.list = QListWidget(); self.list.currentItemChanged.connect(lambda *_: self.update_buttons()); top.addWidget(self.list, 2)
        row = QHBoxLayout()
        self.b_conv = QPushButton("Convert"); self.b_conv.clicked.connect(lambda: self.start("convert"))
        self.b_inst = QPushButton("Install in Assetto Corsa"); self.b_inst.clicked.connect(lambda: self.start("install"))
        self.b_un = QPushButton("Uninstall"); self.b_un.clicked.connect(lambda: self.start("uninstall"))
        self.b_stop = QPushButton("Stop"); self.b_stop.clicked.connect(self.stop)
        for b in (self.b_conv, self.b_inst, self.b_un, self.b_stop):
            row.addWidget(b)
        top.addLayout(row)
        self.status = QLabel(""); self.status.setWordWrap(True); top.addWidget(self.status)
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setFont(QFont("monospace", 9)); top.addWidget(self.log, 2)
        self.fill()
        self.timer = QTimer(self); self.timer.timeout.connect(self.update_buttons); self.timer.start(3000)

    def fill(self):
        old = self.key(); self.list.clear()
        for k in nh5_tracks.available():
            built = nh5_tracks.converted(k)
            it = QListWidgetItem(nh5_tracks.STOCK[k][0] + ("   - installed" if nh5_tracks.installed(k) else "   - converted" if built else "")); it.setData(Qt.UserRole, k); self.list.addItem(it)
            if k == old:
                self.list.setCurrentItem(it)
        if not self.list.count():
            self.status.setText("NASCAR Heat 5 was not found: set its folder in the other tab.")
        self.update_buttons()

    def key(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def busy(self):
        return self.proc is not None and self.proc.state() != QProcess.NotRunning

    def update_buttons(self):
        k, b, ac = self.key(), self.busy(), paths.ac_running()
        self.list.setEnabled(not b); self.b_stop.setEnabled(b and self.step == "convert")
        self.b_conv.setEnabled(bool(k) and not b and not paths.game_running())
        self.b_inst.setEnabled(bool(k) and not b and not ac and nh5_tracks.converted(k))
        self.b_un.setEnabled(bool(k) and not b and not ac and nh5_tracks.installed(k))

    def start(self, step):
        k = self.key()
        if not k or self.busy():
            return
        if step == "convert" and self.other_busy():
            return self.say("The other tab is still converting a track: one at a time.")
        if step == "uninstall" and QMessageBox.question(self, "Uninstall", f"Remove {nh5_tracks.STOCK[k][0]} from Assetto Corsa?") != QMessageBox.Yes:
            return
        self.step, self.stopped, self.rest, self.failed = step, False, b"", False; self.say({"convert": f"Converting {nh5_tracks.STOCK[k][0]}…", "install": "Installing…", "uninstall": "Uninstalling…"}[step])
        p = self.proc = QProcess(self); p.setProcessChannelMode(QProcess.MergedChannels)
        p.readyReadStandardOutput.connect(lambda p=p: self.read(p)); p.finished.connect(lambda code, st, p=p: self.done(p, code, st))
        p.errorOccurred.connect(lambda err, p=p: err == QProcess.FailedToStart and self.done(p, -1, None))
        cmd = paths.worker("ac2nh5.py", "to-ac", *([k] if step == "convert" else [step, k]), "--group"); p.start(cmd[0], cmd[1:]); self.update_buttons()

    def read(self, p):
        *full, self.rest = (self.rest + bytes(p.readAllStandardOutput())).split(b"\n")      # whole lines only
        if full:
            t = b"\n".join(full).decode(errors="replace").replace("\r", ""); self.failed |= any(x.startswith("FAIL ") for x in t.split("\n"))
            self.log.appendPlainText(t); self.log.moveCursor(QTextCursor.End)

    def done(self, p, code, status):
        if p is not self.proc:
            return
        self.read(p); self.proc = None
        if self.stopped:
            work = os.path.join(nh5_tracks.cache(self.key()), "scene.pkl")
            if os.path.isfile(work):
                os.remove(work)                                   # up to 600 MB
            self.say("Stopped.")
        elif code or status == QProcess.CrashExit:
            self.say(f"That did not work (exit {code}): see the log.")
        elif self.step == "convert":
            self.say("Converted. " + ("Some checks failed: see the FAIL lines in the log. The track may still work. " if self.failed else "") + "Press 'Install in Assetto Corsa' (Assetto Corsa closed).")
        else:
            self.say({"install": f"Installed. In Assetto Corsa, pick the Day or Night layout; for Night also the weather “{nh5_tracks.WEATHER_NAME}”.", "uninstall": "Uninstalled."}[self.step])
        self.fill()

    def say(self, t):
        self.status.setText(t); self.log.appendPlainText("> " + t)

    def stop(self):
        if self.busy():
            self.stopped = True; end_process(self.proc)

    def finish(self):
        self.stop()
        if self.proc:
            self.proc.waitForFinished(5000)


class Window(QTabWidget):
    def __init__(self):
        super().__init__(); self.resize(1050, 860)
        self.main, self.to_ac = Main(), ToAC()
        self.to_ac.other_busy, self.main.other_busy = self.main.busy, self.to_ac.busy
        self.addTab(self.main, "Assetto Corsa → Heat 5"); self.addTab(self.to_ac, "Heat 5 → Assetto Corsa")
        self.setWindowTitle(self.main.windowTitle()); self.main.windowTitleChanged.connect(self.setWindowTitle)
        self.currentChanged.connect(lambda i: i == 1 and not self.to_ac.busy() and self.to_ac.fill())

    def closeEvent(self, e):
        if (self.main.busy() or self.to_ac.busy()) and QMessageBox.question(self, "Quit", "A step is still running. Stop it and quit?") != QMessageBox.Yes:
            return e.ignore()
        self.main.finish(); self.to_ac.finish(); e.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv); w = Window(); w.show()
    if len(sys.argv) > 1:
        QTimer.singleShot(200, lambda: w.main.load_path(os.path.abspath(sys.argv[1])))
    sys.exit(app.exec())
