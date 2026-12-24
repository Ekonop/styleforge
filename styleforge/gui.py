"""StyleForge desktop GUI (PyQt6). Same engine as CLI/MCP — no fake state."""
from __future__ import annotations

import os
import sys

try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QFont
    from PyQt6.QtWidgets import (
        QApplication, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout,
        QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
        QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget,
        QVBoxLayout, QWidget)
except ImportError:  # pragma: no cover
    QApplication = None

from .core import Engine, VERSION, mcp_snippet, render_profile

QSS = """
* { font-family: Inter, "Noto Sans", sans-serif; color: #e6e8ee; }
QMainWindow, QWidget#root { background: #0e0f13; }
QWidget#sidebar { background: #12131a; border-right: 1px solid #23252f; }
QLabel#logo { font-size: 19px; font-weight: 700; color: #ffffff; }
QLabel#tagline { font-size: 11px; color: #8a8fa3; }
QLabel#h1 { font-size: 22px; font-weight: 700; color: #ffffff; }
QLabel#h2 { font-size: 14px; font-weight: 600; color: #ffffff; }
QLabel#muted { color: #8a8fa3; font-size: 12px; }
QLabel#small { color: #6b7086; font-size: 11px; }
QPushButton#nav { text-align: left; padding: 9px 12px; border: none;
  border-radius: 8px; background: transparent; color: #a7abc0; font-size: 13px; }
QPushButton#nav:hover { background: #1a1c26; color: #ffffff; }
QPushButton#nav[active="true"] { background: #22242f; color: #ffffff; font-weight: 600; }
QPushButton#primary { background: #5e6ad2; color: white; border: none;
  padding: 9px 18px; border-radius: 8px; font-weight: 600; font-size: 13px; }
QPushButton#primary:hover { background: #6d79e0; }
QPushButton#ghost { background: #1a1c26; color: #d6d9e6; border: 1px solid #2a2d3a;
  padding: 8px 14px; border-radius: 8px; font-size: 13px; }
QPushButton#ghost:hover { background: #22242f; }
QPushButton#danger { background: transparent; color: #e5534b;
  border: 1px solid #4a2a2e; padding: 8px 14px; border-radius: 8px; }
QFrame#card { background: #15161e; border: 1px solid #23252f; border-radius: 12px; }
QFrame#card[selected="true"] { border: 1px solid #5e6ad2; background: #181a28; }
QLabel#chip { background: #1e2a22; color: #57c785; border-radius: 9px;
  padding: 2px 9px; font-size: 11px; font-weight: 600; }
QLabel#chipOff { background: #22242f; color: #8a8fa3; border-radius: 9px;
  padding: 2px 9px; font-size: 11px; }
QLabel#chipWarn { background: #33261a; color: #e8a34c; border-radius: 9px;
  padding: 2px 9px; font-size: 11px; font-weight: 600; }
QLineEdit, QComboBox, QPlainTextEdit { background: #101118; border: 1px solid #2a2d3a;
  border-radius: 8px; padding: 8px 10px; font-size: 13px; selection-background-color: #5e6ad2; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border: 1px solid #5e6ad2; }
QCheckBox { spacing: 8px; font-size: 13px; }
QScrollArea { border: none; background: #0e0f13; }
QWidget#scrollBody { background: #0e0f13; }
QScrollArea > QWidget > QWidget { background: #0e0f13; }
QScrollBar:vertical { background: transparent; width: 10px; }
QScrollBar::handle:vertical { background: #2a2d3a; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""


def label(text, obj="muted", wrap=True):
    w = QLabel(text)
    w.setObjectName(obj)
    w.setWordWrap(wrap)
    return w


def card():
    f = QFrame()
    f.setObjectName("card")
    return f


class MainWindow(QMainWindow):
    def __init__(self, engine=None):
        super().__init__()
        self.eng = engine or Engine()
        self.selected_slug = "product-builder"
        self.setWindowTitle("StyleForge")
        self.resize(1180, 760)
        self.setMinimumSize(1020, 660)

        root = QWidget()
        root.setObjectName("root")
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._sidebar())
        self.pages = QStackedWidget()
        self.page_builders = [self._page_harnesses, self._page_profiles,
                              self._page_apply, self._page_settings]
        self.page_widgets = [None] * len(self.page_builders)
        for i in range(len(self.page_builders)):
            self.pages.addWidget(QWidget())
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(root)
        self.show_page(0)

    # ------------------------------------------------------------- chrome
    def _sidebar(self):
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(216)
        v = QVBoxLayout(side)
        v.setContentsMargins(18, 20, 18, 18)
        v.setSpacing(6)
        v.addWidget(label("◆ StyleForge", "logo", wrap=False))
        v.addWidget(label("Character & output style\nfor every agent harness", "tagline"))
        v.addSpacing(18)
        self.nav_buttons = []
        for i, name in enumerate(["Harnesses", "Profiles", "Apply", "Settings"]):
            b = QPushButton(name)
            b.setObjectName("nav")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=i: self.show_page(i))
            self.nav_buttons.append(b)
            v.addWidget(b)
        v.addStretch(1)
        rows = self.eng.status()
        applied = sum(1 for r in rows if r["applied_profile"])
        detected = sum(1 for r in rows if r["detected"])
        v.addWidget(label(f"{detected} harnesses detected\n{applied} with a profile applied",
                          "small"))
        v.addWidget(label(f"v{VERSION} · {self.eng.plat}", "small"))
        return side

    def show_page(self, index):
        for i, b in enumerate(self.nav_buttons):
            b.setProperty("active", "true" if i == index else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        widget = self.page_builders[index]()
        old = self.pages.widget(index)
        self.pages.removeWidget(old)
        old.deleteLater()
        self.pages.insertWidget(index, widget)
        self.pages.setCurrentIndex(index)

    def _scroll_page(self, title, subtitle):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(30, 26, 30, 20)
        outer.setSpacing(4)
        outer.addWidget(label(title, "h1"))
        outer.addWidget(label(subtitle, "muted"))
        outer.addSpacing(12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        body.setObjectName("scrollBody")
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 10, 10)
        v.setSpacing(10)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        return page, v

    # ---------------------------------------------------------- harnesses
    def _page_harnesses(self):
        page, v = self._scroll_page(
            "Harnesses",
            "Agent tools detected on this machine. A profile is applied as a "
            "managed block in each global instruction file — your existing "
            "content is preserved and backed up.")
        rows = self.eng.status()
        if not any(r["applied_profile"] for r in rows):
            banner = card()
            bv = QVBoxLayout(banner)
            bv.setContentsMargins(18, 16, 18, 16)
            bv.addWidget(label("Welcome — no profile applied yet", "h2"))
            bv.addWidget(label(
                "Start with Product Builder: the anti-stub profile (real "
                "definition of done, verification gate, honest reporting). "
                "You will see a dry-run preview before anything is written."))
            btn = QPushButton("Preview applying Product Builder")
            btn.setObjectName("primary")
            btn.clicked.connect(lambda: self.show_page(2))
            row = QHBoxLayout()
            row.addWidget(btn)
            row.addStretch(1)
            bv.addLayout(row)
            v.addWidget(banner)
        for r in rows:
            if not r["detected"] and not r["applied_profile"]:
                continue
            c = card()
            h = QHBoxLayout(c)
            h.setContentsMargins(18, 14, 18, 14)
            left = QVBoxLayout()
            left.setSpacing(3)
            left.addWidget(label(r["name"], "h2"))
            left.addWidget(label(r["path"], "small"))
            if r["binary"]:
                left.addWidget(label(r["binary"], "small"))
            h.addLayout(left, 1)
            chip = QLabel(r["confidence"])
            chip.setObjectName("chip" if r["detected"] else "chipOff")
            chip.setFixedHeight(26)
            h.addWidget(chip)
            if r["drift"]:
                warn = QLabel("drift — block edited")
                warn.setObjectName("chipWarn")
                warn.setFixedHeight(26)
                h.addWidget(warn)
            state = QLabel(r["applied_profile"] or "no profile")
            state.setObjectName("chip" if r["applied_profile"] else "chipOff")
            state.setFixedHeight(26)
            h.addWidget(state)
            v.addWidget(c)
        undetected = [r["name"] for r in rows if not r["detected"]]
        if undetected:
            v.addWidget(label("Not detected: " + ", ".join(undetected), "small"))
        v.addStretch(1)
        return page

    # ----------------------------------------------------------- profiles
    def _page_profiles(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(30, 26, 30, 20)
        outer.setSpacing(4)
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.addWidget(label("Profiles", "h1"))
        titles.addWidget(label("Character, tone and work rules. Pick one, "
                               "tweak it, apply it everywhere.", "muted"))
        head.addLayout(titles, 1)
        new_btn = QPushButton("+ New profile")
        new_btn.setObjectName("primary")
        new_btn.clicked.connect(self._new_profile)
        head.addWidget(new_btn)
        outer.addLayout(head)
        outer.addSpacing(12)

        split = QHBoxLayout()
        split.setSpacing(16)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        grid_host = QWidget()
        grid_host.setObjectName("scrollBody")
        grid = QVBoxLayout(grid_host)
        grid.setContentsMargins(0, 0, 8, 8)
        grid.setSpacing(10)
        for p in self.eng.store.list():
            c = card()
            c.setProperty("selected", "true" if p["slug"] == self.selected_slug else "false")
            cv = QVBoxLayout(c)
            cv.setContentsMargins(16, 13, 16, 13)
            cv.setSpacing(3)
            cv.addWidget(label(p["name"], "h2"))
            cv.addWidget(label(p["description"]))
            cv.addWidget(label(p["slug"], "small"))
            c.mousePressEvent = lambda _e, slug=p["slug"]: self._select_profile(slug)
            c.setCursor(Qt.CursorShape.PointingHandCursor)
            grid.addWidget(c)
        grid.addStretch(1)
        scroll.setWidget(grid_host)
        split.addWidget(scroll, 5)
        split.addWidget(self._profile_editor(), 6)
        outer.addLayout(split, 1)
        return page

    def _select_profile(self, slug):
        self.selected_slug = slug
        self.show_page(1)

    def _new_profile(self):
        self.selected_slug = ""
        self.show_page(1)

    def _profile_editor(self):
        host = QWidget()
        host.setObjectName("scrollBody")
        v = QVBoxLayout(host)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        try:
            p = self.eng.store.get(self.selected_slug) if self.selected_slug else None
        except KeyError:
            p = None
        self.ed = {}
        fields = [("name", "Name"), ("description", "Description"),
                  ("character", "Character"), ("tone", "Tone"),
                  ("verbosity", "Verbosity"), ("autonomy", "Autonomy"),
                  ("output_format", "Output format"),
                  ("stub_policy", "Stub policy")]
        for key, title in fields:
            v.addWidget(label(title, "small"))
            if key in ("name", "tone"):
                edit = QLineEdit(p[key] if p else "")
            else:
                edit = QPlainTextEdit(p[key] if p else "")
                edit.setMaximumHeight(54)
            self.ed[key] = edit
            v.addWidget(edit)
        for key, title in [("work_rules", "Work rules (one per line)"),
                           ("definition_of_done", "Definition of done (one per line)"),
                           ("verification", "Verification (one per line)"),
                           ("reporting", "Reporting (one per line)")]:
            v.addWidget(label(title, "small"))
            edit = QPlainTextEdit("\n".join(p[key]) if p else "")
            edit.setMaximumHeight(74)
            self.ed[key] = edit
            v.addWidget(edit)
        row = QHBoxLayout()
        save = QPushButton("Save profile")
        save.setObjectName("primary")
        save.clicked.connect(self._save_profile)
        apply_btn = QPushButton("Apply this profile →")
        apply_btn.setObjectName("ghost")
        apply_btn.clicked.connect(lambda: self.show_page(2))
        row.addWidget(save)
        row.addWidget(apply_btn)
        row.addStretch(1)
        v.addLayout(row)
        if p:
            v.addWidget(label("Rendered instruction block preview", "small"))
            preview = QPlainTextEdit(render_profile(p))
            preview.setReadOnly(True)
            preview.setMaximumHeight(150)
            v.addWidget(preview)
        v.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(host)
        return scroll

    def _save_profile(self):
        profile = {}
        for key, edit in self.ed.items():
            if isinstance(edit, QPlainTextEdit) and key in (
                    "work_rules", "definition_of_done", "verification", "reporting"):
                profile[key] = [l.strip() for l in edit.toPlainText().splitlines() if l.strip()]
            elif isinstance(edit, QPlainTextEdit):
                profile[key] = edit.toPlainText().strip()
            else:
                profile[key] = edit.text().strip()
        if not profile["name"]:
            QMessageBox.warning(self, "StyleForge", "Give the profile a name first.")
            return
        saved = self.eng.store.save(profile)
        self.selected_slug = saved["slug"]
        QMessageBox.information(self, "StyleForge",
                                f"Saved profile '{saved['name']}' ({saved['slug']}).")
        self.show_page(1)

    # -------------------------------------------------------------- apply
    def _page_apply(self):
        page, v = self._scroll_page(
            "Apply profile",
            "Writes a managed block into each selected harness's global "
            "instruction file. Existing content is preserved; a timestamped "
            "backup is taken first; re-applying is a no-op.")
        row = QHBoxLayout()
        row.addWidget(label("Profile", "h2"))
        self.apply_combo = QComboBox()
        for p in self.eng.store.list():
            self.apply_combo.addItem(f"{p['name']}  ({p['slug']})", p["slug"])
        idx = self.apply_combo.findData(self.selected_slug)
        if idx >= 0:
            self.apply_combo.setCurrentIndex(idx)
        row.addWidget(self.apply_combo, 1)
        v.addLayout(row)
        v.addWidget(label("Harnesses", "h2"))
        self.apply_checks = {}
        for r in self.eng.status():
            if not r["detected"]:
                continue
            cb = QCheckBox(f"{r['name']}   —   {r['path']}")
            cb.setChecked(True)
            self.apply_checks[r["harness"]] = cb
            v.addWidget(cb)
        btns = QHBoxLayout()
        dry = QPushButton("Dry-run preview")
        dry.setObjectName("ghost")
        dry.clicked.connect(lambda: self._do_apply(dry_run=True))
        go = QPushButton("Apply with backups")
        go.setObjectName("primary")
        go.clicked.connect(lambda: self._do_apply(dry_run=False))
        btns.addWidget(dry)
        btns.addWidget(go)
        btns.addStretch(1)
        v.addLayout(btns)
        self.apply_output = QPlainTextEdit()
        self.apply_output.setReadOnly(True)
        self.apply_output.setPlaceholderText(
            "Dry-run diff and apply results appear here.")
        self.apply_output.setMinimumHeight(240)
        v.addWidget(self.apply_output)
        v.addStretch(1)
        return page

    def _do_apply(self, dry_run):
        slug = self.apply_combo.currentData()
        harnesses = [h for h, cb in self.apply_checks.items() if cb.isChecked()]
        if not harnesses:
            QMessageBox.warning(self, "StyleForge", "Select at least one harness.")
            return
        if dry_run:
            _profile, plans = self.eng.plan_apply(slug, harnesses)
            text = []
            for plan in plans:
                text.append(f"=== {plan['name']}  {plan['path']}  "
                            f"({'change' if plan['changed'] else 'unchanged'}) ===")
                text.append(plan["diff"] or "(no change)")
            text.append("\nDry run only — nothing written.")
            self.apply_output.setPlainText("\n".join(text))
            return
        confirm = QMessageBox.question(
            self, "Apply profile",
            f"Apply '{slug}' to {len(harnesses)} harness(es)?\n"
            "Backups are taken first; undo anytime with Remove in Settings.")
        if confirm != QMessageBox.StandardButton.Yes:
            return
        result = self.eng.apply(slug, harnesses)
        lines = [f"{r['action']:<10} {r['name']}  {r['path']}"
                 + (f"\n           backup: {r['backup']}" if r.get("backup") else "")
                 for r in result["results"]]
        self.apply_output.setPlainText("\n".join(lines))
        self.selected_slug = slug

    # ----------------------------------------------------------- settings
    def _page_settings(self):
        page, v = self._scroll_page(
            "Settings",
            "Where StyleForge keeps profiles and backups, health checks, "
            "MCP connection, and removal.")
        report = self.eng.doctor()
        c = card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(18, 16, 18, 16)
        cv.addWidget(label("Health", "h2"))
        for check in report["checks"]:
            cv.addWidget(label(f"{'✓' if check['ok'] else '✗'}  {check['check']} — "
                               f"{check['detail']}"))
        cv.addWidget(label(f"Config: {report['config_dir']}", "small"))
        cv.addWidget(label(f"Profiles: {self.eng.store.dir}", "small"))
        cv.addWidget(label(f"Backups: {self.eng.backup_root}", "small"))
        v.addWidget(c)

        c2 = card()
        cv2 = QVBoxLayout(c2)
        cv2.setContentsMargins(18, 16, 18, 16)
        cv2.addWidget(label("MCP server — let other agents create styles", "h2"))
        cv2.addWidget(label(
            "StyleForge ships a built-in MCP server (stdio). Add this to a "
            "harness's MCP config and that agent can call detect_harnesses, "
            "list_profiles, create_profile, update_profile, apply_profile "
            "and status."))
        snippet = QPlainTextEdit(mcp_snippet("claude"))
        snippet.setReadOnly(True)
        snippet.setMaximumHeight(110)
        cv2.addWidget(snippet)
        cv2.addWidget(label("Other harnesses: styleforge mcp-config codex | "
                            "opencode | continue | cursor", "small"))
        v.addWidget(c2)

        c3 = card()
        cv3 = QVBoxLayout(c3)
        cv3.setContentsMargins(18, 16, 18, 16)
        cv3.addWidget(label("Remove StyleForge blocks", "h2"))
        cv3.addWidget(label("Removes the managed block from every harness "
                            "instruction file (backups taken first). "
                            "Your own content stays untouched."))
        row = QHBoxLayout()
        rm = QPushButton("Remove from all harnesses")
        rm.setObjectName("danger")
        rm.clicked.connect(self._remove_all)
        row.addWidget(rm)
        row.addStretch(1)
        cv3.addLayout(row)
        v.addWidget(c3)
        v.addStretch(1)
        return page

    def _remove_all(self):
        confirm = QMessageBox.question(
            self, "Remove StyleForge",
            "Remove managed blocks from all detected harnesses?")
        if confirm != QMessageBox.StandardButton.Yes:
            return
        results = self.eng.remove()
        QMessageBox.information(
            self, "StyleForge",
            "\n".join(f"{r['action']}: {r['harness']}" for r in results)
            or "Nothing to remove.")
        self.show_page(0)


def main():
    if QApplication is None:
        print("StyleForge GUI needs PyQt6:  pip install PyQt6\n"
              "The CLI and MCP server work without it: styleforge setup")
        return 2
    app = QApplication(sys.argv)
    app.setApplicationName("StyleForge")
    app.setStyleSheet(QSS)
    font = QFont("Inter")
    font.setPointSize(10)
    app.setFont(font)
    win = MainWindow()
    page = int(os.environ.get("STYLEFORGE_PAGE", "0"))
    if page:
        win.show_page(page)
    win.show()
    shot = os.environ.get("STYLEFORGE_SCREENSHOT")
    if shot:
        app.processEvents()
        win.grab().save(shot)
        print(f"screenshot saved: {shot}")
        return 0
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
