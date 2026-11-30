"""PickShot main window, thumbnail grid, detail panel, loupe and compare views."""
from __future__ import annotations

import os
from collections import OrderedDict

from PySide6.QtCore import (QAbstractListModel, QItemSelectionModel, QModelIndex, QRect, QRectF,
                            QSettings, QSize, Qt, QTimer, Signal)
from PySide6.QtGui import (QAction, QColor, QFont, QImageReader, QKeySequence, QPainter, QPainterPath,
                           QPen, QPixmap)
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel, QListView, QMainWindow,
                               QMessageBox, QProgressBar, QPushButton, QRadioButton, QScrollArea,
                               QSlider, QSpinBox, QSplitter, QStyle, QStyledItemDelegate, QToolBar,
                               QVBoxLayout, QWidget)

from . import __version__
from .project import APPROVED, NONE, REJECTED, Project
from .scoring import FLAG_TEXT, LABELS, WEIGHTS, AutoSelectOptions, auto_select
from .workers import AnalysisWorker, ExportWorker

GREEN = QColor("#3ecf6e")
RED = QColor("#e5484d")
AMBER = QColor("#f5a524")
ACCENT = QColor("#4f8cff")
CARD = QColor("#26282c")
CARD_SEL = QColor("#34404f")
MUTED = QColor("#8a8f98")

FILE_ROLE = Qt.UserRole + 1


def score_color(score: float) -> QColor:
    if score >= 70:
        return GREEN
    if score >= 50:
        return AMBER
    return RED


def load_scaled(path: str, size: QSize) -> QPixmap:
    """Decode an image already scaled to fit `size` (fast for big JPEGs)."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    full = reader.size()
    if full.isValid():
        # The scaled size applies before EXIF rotation, so fit the long side only.
        m = max(size.width(), size.height(), 1)
        if max(full.width(), full.height()) > m:
            reader.setScaledSize(full.scaled(QSize(m, m), Qt.KeepAspectRatio))
    img = reader.read()
    return QPixmap.fromImage(img) if not img.isNull() else QPixmap()


class PixmapCache:
    def __init__(self, limit: int = 1500):
        self.limit = limit
        self._d: OrderedDict[str, QPixmap] = OrderedDict()

    def get(self, path: str) -> QPixmap | None:
        pm = self._d.get(path)
        if pm is not None:
            self._d.move_to_end(path)
            return pm
        if not os.path.exists(path):
            return None
        pm = QPixmap(path)
        if pm.isNull():
            return None
        self._d[path] = pm
        if len(self._d) > self.limit:
            self._d.popitem(last=False)
        return pm

    def drop(self, path: str) -> None:
        self._d.pop(path, None)


# --------------------------------------------------------------------------- grid model
class ThumbModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.project: Project | None = None
        self.items: list[str] = []

    def set_items(self, project: Project | None, items: list[str]) -> None:
        self.beginResetModel()
        self.project, self.items = project, items
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        name = self.items[index.row()]
        if role in (Qt.DisplayRole, FILE_ROLE):
            return name
        if role == Qt.ToolTipRole and self.project:
            r = self.project.records.get(name)
            if r and "score" in r:
                flags = ", ".join(FLAG_TEXT[f] for f in r.get("flags", []))
                return f"{name}\nNota {r['score']:.0f}" + (f"\n{flags}" if flags else "")
            return name
        return None

    def refresh_rows(self, names: set[str] | None = None) -> None:
        if not self.items:
            return
        if names is None:
            self.dataChanged.emit(self.index(0), self.index(len(self.items) - 1))
            return
        for i, n in enumerate(self.items):
            if n in names:
                self.dataChanged.emit(self.index(i), self.index(i))


class ThumbDelegate(QStyledItemDelegate):
    def __init__(self, window: "MainWindow"):
        super().__init__(window)
        self.w = window
        self.size = 190

    def sizeHint(self, option, index):
        return QSize(self.size, self.size + 26)

    def paint(self, p: QPainter, option, index):
        proj = self.w.project
        name = index.data(FILE_ROLE)
        if proj is None or name is None:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        rect = option.rect.adjusted(4, 4, -4, -4)
        selected = bool(option.state & QStyle.State_Selected)
        status = proj.status(name)

        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), 8, 8)
        p.fillPath(path, CARD_SEL if selected else CARD)

        img_rect = rect.adjusted(6, 6, -6, -26)
        pm = self.w.thumbs.get(proj.thumb(name))
        rec = proj.records.get(name)
        if pm:
            sc = pm.scaled(img_rect.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            x = img_rect.x() + (img_rect.width() - sc.width()) // 2
            y = img_rect.y() + (img_rect.height() - sc.height()) // 2
            if status == REJECTED:
                p.setOpacity(0.35)
            p.drawPixmap(x, y, sc)
            p.setOpacity(1.0)
        else:
            p.setPen(MUTED)
            p.drawText(img_rect, Qt.AlignCenter, "analisando…" if rec is None else "sem prévia")

        # status border
        if status in (APPROVED, REJECTED) or selected:
            col = ACCENT if selected else (GREEN if status == APPROVED else RED)
            p.setPen(QPen(col, 3 if selected else 2))
            p.drawRoundedRect(QRectF(rect).adjusted(1, 1, -1, -1), 8, 8)

        f = QFont(p.font())
        f.setPointSizeF(8.5)
        f.setBold(True)
        p.setFont(f)

        if rec and "score" in rec:
            badge = QRect(img_rect.x() + 4, img_rect.y() + 4, 34, 20)
            bp = QPainterPath()
            bp.addRoundedRect(QRectF(badge), 5, 5)
            p.fillPath(bp, score_color(rec["score"]))
            p.setPen(QColor("#111"))
            p.drawText(badge, Qt.AlignCenter, f"{rec['score']:.0f}")

            gs = rec.get("group_size", 1)
            if gs > 1:
                best = rec.get("group_rank") == 1
                txt = f"{'★ ' if best else ''}{rec['group_rank']}/{gs}"
                gb = QRect(img_rect.right() - 54, img_rect.y() + 4, 50, 20)
                gp = QPainterPath()
                gp.addRoundedRect(QRectF(gb), 5, 5)
                p.fillPath(gp, QColor(0, 0, 0, 170))
                p.setPen(AMBER if best else QColor("#ddd"))
                p.drawText(gb, Qt.AlignCenter, txt)

            if rec.get("flags") and set(rec["flags"]) - {"noface"}:
                fb = QRect(img_rect.x() + 4, img_rect.bottom() - 24, 20, 20)
                fp = QPainterPath()
                fp.addEllipse(QRectF(fb))
                p.fillPath(fp, RED)
                p.setPen(QColor("white"))
                p.drawText(fb, Qt.AlignCenter, "!")

        # caption: stars + file name
        cap = QRect(rect.x() + 8, rect.bottom() - 22, rect.width() - 16, 18)
        stars = proj.stars(name)
        f.setBold(False)
        p.setFont(f)
        if stars:
            p.setPen(AMBER)
            p.drawText(cap, Qt.AlignLeft | Qt.AlignVCenter, "★" * stars)
        p.setPen(MUTED)
        p.drawText(cap, Qt.AlignRight | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(name, Qt.ElideMiddle, cap.width() - 14 * stars - 6))
        p.restore()


# --------------------------------------------------------------------------- detail panel
class ScoreBar(QWidget):
    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        self.label, self.value = label, 0.0
        self.setMinimumHeight(22)

    def set_value(self, v: float) -> None:
        self.value = v
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect()
        p.setPen(QColor("#cfd3da"))
        p.drawText(QRect(0, 0, 150, r.height()), Qt.AlignVCenter, self.label)
        bar = QRectF(150, r.height() / 2 - 4, r.width() - 190, 8)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#3a3d43"))
        p.drawRoundedRect(bar, 4, 4)
        p.setBrush(score_color(self.value * 100))
        p.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * self.value, bar.height()), 4, 4)
        p.setPen(QColor("#cfd3da"))
        p.drawText(QRect(r.width() - 34, 0, 34, r.height()), Qt.AlignRight | Qt.AlignVCenter,
                   f"{self.value * 100:.0f}")


class PreviewLabel(QLabel):
    """Keeps the pixmap fitted to the widget."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pm = QPixmap()
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(200, 200)

    def set_pixmap(self, pm: QPixmap) -> None:
        self._pm = pm
        self._fit()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def _fit(self):
        if self._pm.isNull():
            self.clear()
            return
        self.setPixmap(self._pm.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))


class DetailPanel(QWidget):
    statusRequested = Signal(str)
    starsRequested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        self.preview = PreviewLabel()
        lay.addWidget(self.preview, 1)

        self.title = QLabel("Nenhuma foto selecionada")
        self.title.setStyleSheet("font-size: 14px; font-weight: 600;")
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        self.score = QLabel("")
        self.score.setStyleSheet("font-size: 28px; font-weight: 700;")
        lay.addWidget(self.score)

        self.bars = {k: ScoreBar(LABELS[k]) for k in WEIGHTS}
        for b in self.bars.values():
            lay.addWidget(b)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setStyleSheet("color: #9aa0a8;")
        lay.addWidget(self.info)

        row = QHBoxLayout()
        self.btn_ok = QPushButton("Aprovar (P)")
        self.btn_no = QPushButton("Rejeitar (X)")
        self.btn_clear = QPushButton("Limpar (U)")
        self.btn_ok.setStyleSheet("background:#1f5f3a;")
        self.btn_no.setStyleSheet("background:#6b2426;")
        self.btn_ok.clicked.connect(lambda: self.statusRequested.emit(APPROVED))
        self.btn_no.clicked.connect(lambda: self.statusRequested.emit(REJECTED))
        self.btn_clear.clicked.connect(lambda: self.statusRequested.emit(NONE))
        for b in (self.btn_ok, self.btn_no, self.btn_clear):
            b.setFocusPolicy(Qt.NoFocus)
            row.addWidget(b)
        lay.addLayout(row)
        self.set_record(None, None)

    def set_record(self, project: Project | None, name: str | None) -> None:
        enabled = bool(project and name)
        for b in (self.btn_ok, self.btn_no, self.btn_clear):
            b.setEnabled(enabled)
        if not enabled:
            self.preview.set_pixmap(QPixmap())
            self.title.setText("Nenhuma foto selecionada")
            self.score.setText("")
            self.info.setText("")
            for b in self.bars.values():
                b.set_value(0)
            return
        rec = project.records.get(name, {})
        thumb = QPixmap(project.thumb(name))
        self.preview.set_pixmap(thumb)
        QTimer.singleShot(0, lambda: self._load_full(project.path(name), name))

        st = {APPROVED: "✔ aprovada", REJECTED: "✖ rejeitada", NONE: ""}[project.status(name)]
        stars = project.stars(name)
        self.title.setText(f"{name}   {('★' * stars) if stars else ''}   {st}")
        if "score" in rec:
            self.score.setText(f"{rec['score']:.0f}")
            self.score.setStyleSheet(f"font-size: 28px; font-weight: 700; color: {score_color(rec['score']).name()};")
            for k, b in self.bars.items():
                b.set_value(rec["parts"].get(k, 0))
            lines = []
            if rec.get("group_size", 1) > 1:
                lines.append(f"Sequência com {rec['group_size']} fotos parecidas — esta é a "
                             f"{rec['group_rank']}ª melhor.")
            nf = len(rec.get("faces", []))
            lines.append(f"Pessoas detectadas: {nf}")
            if rec.get("flags"):
                lines.append("Alertas: " + ", ".join(FLAG_TEXT[f] for f in rec["flags"]))
            self.info.setText("\n".join(lines))
        else:
            self.score.setText("…")
            self.info.setText(rec.get("error", "Ainda não analisada."))
        self._current = name

    def _load_full(self, path: str, name: str) -> None:
        if getattr(self, "_current", None) != name:
            return
        target = self.preview.size() * self.devicePixelRatioF()
        pm = load_scaled(path, target)
        if not pm.isNull() and getattr(self, "_current", None) == name:
            self.preview.set_pixmap(pm)


# --------------------------------------------------------------------------- loupe / compare
class LoupeDialog(QDialog):
    """Full-screen single-photo viewer. Arrow keys navigate, P/X/U/0-5 mark."""

    def __init__(self, window: "MainWindow"):
        super().__init__(window)
        self.w = window
        self.setWindowTitle("PickShot — visualização")
        self.setStyleSheet("background:#111;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.label = PreviewLabel()
        lay.addWidget(self.label, 1)
        self.caption = QLabel()
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setStyleSheet("color:#ddd; font-size:14px; padding:8px; background:#1b1c1f;")
        lay.addWidget(self.caption)
        self.refresh()

    def refresh(self):
        name = self.w.current_name()
        if not name:
            self.close()
            return
        proj = self.w.project
        self.label.set_pixmap(QPixmap(proj.thumb(name)))
        QTimer.singleShot(0, lambda: self._full(name))
        rec = proj.records.get(name, {})
        st = {APPROVED: "✔ APROVADA", REJECTED: "✖ REJEITADA", NONE: ""}[proj.status(name)]
        sc = f"Nota {rec['score']:.0f}" if "score" in rec else ""
        self.caption.setText(f"{name}    {sc}    {'★' * proj.stars(name)}    {st}"
                             "      ←/→ navegar · P aprovar · X rejeitar · U limpar · 0-5 estrelas · Esc fechar")

    def _full(self, name):
        if self.w.current_name() != name:
            return
        pm = load_scaled(self.w.project.path(name), self.label.size() * self.devicePixelRatioF())
        if not pm.isNull():
            self.label.set_pixmap(pm)

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Escape, Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.close()
        elif k in (Qt.Key_Right, Qt.Key_Down):
            self.w.step(1)
            self.refresh()
        elif k in (Qt.Key_Left, Qt.Key_Up):
            self.w.step(-1)
            self.refresh()
        elif self.w.handle_mark_key(e):
            self.refresh()
        else:
            super().keyPressEvent(e)


class CompareDialog(QDialog):
    def __init__(self, window: "MainWindow", names: list[str]):
        super().__init__(window)
        self.setWindowTitle("PickShot — comparar")
        self.setStyleSheet("background:#111; color:#ddd;")
        self.w, self.names = window, names[:4]
        grid = QGridLayout(self)
        cols = 2 if len(self.names) > 1 else 1
        self.cells = []
        for i, name in enumerate(self.names):
            box = QVBoxLayout()
            lbl = PreviewLabel()
            cap = QLabel()
            cap.setAlignment(Qt.AlignCenter)
            box.addWidget(lbl, 1)
            box.addWidget(cap)
            cont = QWidget()
            cont.setLayout(box)
            grid.addWidget(cont, i // cols, i % cols)
            self.cells.append((name, lbl, cap))
        hint = QLabel("Clique em uma foto para aprová-la e rejeitar as outras · Esc fecha")
        hint.setAlignment(Qt.AlignCenter)
        grid.addWidget(hint, 2, 0, 1, cols)
        self.refresh()
        QTimer.singleShot(50, self._full)

    def refresh(self):
        proj = self.w.project
        for name, lbl, cap in self.cells:
            if lbl.pixmap() is None or lbl.pixmap().isNull():
                lbl.set_pixmap(QPixmap(proj.thumb(name)))
            rec = proj.records.get(name, {})
            st = {APPROVED: "✔", REJECTED: "✖", NONE: ""}[proj.status(name)]
            cap.setText(f"{st} {name} — nota {rec.get('score', 0):.0f}")
            lbl.mousePressEvent = (lambda n: (lambda e: self._pick(n)))(name)

    def _full(self):
        for name, lbl, _ in self.cells:
            pm = load_scaled(self.w.project.path(name), lbl.size() * self.devicePixelRatioF())
            if not pm.isNull():
                lbl.set_pixmap(pm)

    def _pick(self, name):
        for n, _, _ in self.cells:
            self.w.project.set_status(n, APPROVED if n == name else REJECTED)
        self.w.project.save_decisions()
        self.w.after_marks({n for n, _, _ in self.cells})
        self.refresh()


# --------------------------------------------------------------------------- dialogs
class AutoSelectDialog(QDialog):
    def __init__(self, parent, total: int, settings: QSettings):
        super().__init__(parent)
        self.setWindowTitle("Seleção automática")
        self.s = settings
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(
            "O PickShot aprova as fotos com melhor nota e rejeita as demais.\n"
            "Fotos que você marcou manualmente não são alteradas."))

        self.r_count = QRadioButton("Quantidade fixa de fotos")
        self.r_pct = QRadioButton("Porcentagem do total")
        self.r_score = QRadioButton("Todas acima de uma nota mínima")
        grp = QButtonGroup(self)
        for b in (self.r_count, self.r_pct, self.r_score):
            grp.addButton(b)
        self.count = QSpinBox()
        self.count.setRange(1, max(1, total))
        self.count.setValue(min(total, int(settings.value("auto/count", 400))))
        self.pct = QDoubleSpinBox()
        self.pct.setRange(1, 100)
        self.pct.setSuffix(" %")
        self.pct.setValue(float(settings.value("auto/pct", 50)))
        self.minscore = QSpinBox()
        self.minscore.setRange(0, 100)
        self.minscore.setValue(int(settings.value("auto/min", 60)))
        form = QGridLayout()
        form.addWidget(self.r_count, 0, 0)
        form.addWidget(self.count, 0, 1)
        form.addWidget(self.r_pct, 1, 0)
        form.addWidget(self.pct, 1, 1)
        form.addWidget(self.r_score, 2, 0)
        form.addWidget(self.minscore, 2, 1)
        lay.addLayout(form)
        {"count": self.r_count, "percent": self.r_pct, "score": self.r_score}[
            settings.value("auto/mode", "count")].setChecked(True)

        opts = QFormLayout()
        self.per_group = QSpinBox()
        self.per_group.setRange(0, 20)
        self.per_group.setSpecialValueText("sem limite")
        self.per_group.setValue(int(settings.value("auto/pergroup", 2)))
        opts.addRow("Máximo por sequência de fotos parecidas:", self.per_group)
        self.skip_blur = QCheckBox("Nunca aprovar fotos desfocadas")
        self.skip_blur.setChecked(settings.value("auto/skipblur", "true") == "true")
        self.skip_eyes = QCheckBox("Nunca aprovar olhos possivelmente fechados")
        self.skip_eyes.setChecked(settings.value("auto/skipeyes", "false") == "true")
        opts.addRow(self.skip_blur)
        opts.addRow(self.skip_eyes)
        lay.addLayout(opts)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Selecionar")
        bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def options(self) -> AutoSelectOptions:
        mode = "count" if self.r_count.isChecked() else "percent" if self.r_pct.isChecked() else "score"
        skip = {"error"}
        if self.skip_blur.isChecked():
            skip.add("blur")
        if self.skip_eyes.isChecked():
            skip.add("eyes")
        s = self.s
        s.setValue("auto/mode", mode)
        s.setValue("auto/count", self.count.value())
        s.setValue("auto/pct", self.pct.value())
        s.setValue("auto/min", self.minscore.value())
        s.setValue("auto/pergroup", self.per_group.value())
        s.setValue("auto/skipblur", "true" if self.skip_blur.isChecked() else "false")
        s.setValue("auto/skipeyes", "true" if self.skip_eyes.isChecked() else "false")
        return AutoSelectOptions(mode=mode, count=self.count.value(), percent=self.pct.value(),
                                 min_score=self.minscore.value(), max_per_group=self.per_group.value(),
                                 skip_flags=skip)


# --------------------------------------------------------------------------- main window
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"PickShot {__version__}")
        self.resize(1500, 920)
        self.settings = QSettings("PickShot", "PickShot")
        self.project: Project | None = None
        self.thumbs = PixmapCache()
        self.worker: AnalysisWorker | None = None
        self.exporter: ExportWorker | None = None
        self._pending_records: list[dict] = []

        self._build_toolbar()
        self._build_body()
        self._build_status()
        self._update_actions()

        self._flush_timer = QTimer(self)
        self._flush_timer.setInterval(400)
        self._flush_timer.timeout.connect(self._flush_records)

        last = self.settings.value("last_folder", "")
        if last and os.path.isdir(last):
            QTimer.singleShot(200, lambda: self.open_folder(last))

    # ---------- layout ----------
    def _build_toolbar(self):
        tb = QToolBar("Principal")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(tb)

        def act(text, slot, shortcut=None):
            a = QAction(text, self)
            a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            tb.addAction(a)
            return a

        self.a_open = act("📂  Abrir pasta", self.choose_folder, "Ctrl+O")
        self.a_auto = act("✨  Seleção automática", self.run_auto, "Ctrl+Shift+A")
        self.a_reset = act("↺  Limpar seleção automática", self.reset_auto)
        tb.addSeparator()
        self.a_compare = act("⧉  Comparar (C)", self.compare)
        self.a_loupe = act("🔍  Ampliar (Espaço)", self.open_loupe)
        tb.addSeparator()
        self.a_export = act("⬇  Exportar aprovadas", self.export, "Ctrl+E")
        tb.addSeparator()
        act("?  Atalhos", self.show_help, "F1")

    def _build_body(self):
        split = QSplitter(Qt.Horizontal)
        self.setCentralWidget(split)

        # --- filters sidebar
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(10, 10, 10, 10)
        g = QGroupBox("Mostrar")
        gl = QVBoxLayout(g)
        self.f_status = QComboBox()
        self.f_status.addItems(["Todas", "Aprovadas", "Rejeitadas", "Sem marcação"])
        gl.addWidget(self.f_status)
        gl.addWidget(QLabel("Nota mínima"))
        self.f_min = QSlider(Qt.Horizontal)
        self.f_min.setRange(0, 100)
        self.f_min_lbl = QLabel("0")
        row = QHBoxLayout()
        row.addWidget(self.f_min)
        row.addWidget(self.f_min_lbl)
        gl.addLayout(row)
        self.f_best = QCheckBox("Só a melhor de cada sequência")
        self.f_flags = QCheckBox("Só fotos com alerta")
        self.f_stars = QComboBox()
        self.f_stars.addItems(["Qualquer estrela", "★ ou mais", "★★ ou mais", "★★★ ou mais",
                               "★★★★ ou mais", "★★★★★"])
        gl.addWidget(self.f_best)
        gl.addWidget(self.f_flags)
        gl.addWidget(self.f_stars)
        sl.addWidget(g)

        g2 = QGroupBox("Ordenar")
        g2l = QVBoxLayout(g2)
        self.f_sort = QComboBox()
        self.f_sort.addItems(["Ordem de captura", "Maior nota", "Menor nota", "Nome do arquivo"])
        g2l.addWidget(self.f_sort)
        sl.addWidget(g2)

        g3 = QGroupBox("Miniaturas")
        g3l = QVBoxLayout(g3)
        self.f_size = QSlider(Qt.Horizontal)
        self.f_size.setRange(120, 340)
        self.f_size.setValue(int(self.settings.value("thumb_size", 190)))
        g3l.addWidget(self.f_size)
        self.f_advance = QCheckBox("Avançar após marcar")
        self.f_advance.setChecked(self.settings.value("advance", "true") == "true")
        g3l.addWidget(self.f_advance)
        sl.addWidget(g3)

        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet("color:#b8bdc5; line-height: 140%;")
        sl.addWidget(self.summary)
        sl.addStretch(1)
        side.setMinimumWidth(230)
        side.setMaximumWidth(300)
        split.addWidget(side)

        # --- grid
        self.model = ThumbModel(self)
        self.view = QListView()
        self.view.setViewMode(QListView.IconMode)
        self.view.setResizeMode(QListView.Adjust)
        self.view.setMovement(QListView.Static)
        self.view.setUniformItemSizes(True)
        self.view.setSpacing(2)
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.view.setModel(self.model)
        self.delegate = ThumbDelegate(self)
        self.delegate.size = self.f_size.value()
        self.view.setItemDelegate(self.delegate)
        self.view.setStyleSheet("QListView { background:#1b1c1f; border:none; }")
        self.view.selectionModel().currentChanged.connect(self._on_current)
        self.view.doubleClicked.connect(lambda _: self.open_loupe())
        self.view.installEventFilter(self)
        split.addWidget(self.view)

        # --- detail
        self.detail = DetailPanel()
        self.detail.statusRequested.connect(self.mark_selected)
        self.detail.setMinimumWidth(340)
        split.addWidget(self.detail)
        split.setStretchFactor(1, 1)
        split.setSizes([250, 900, 420])

        for w in (self.f_status, self.f_sort, self.f_stars):
            w.currentIndexChanged.connect(self.apply_filters)
        for w in (self.f_best, self.f_flags):
            w.toggled.connect(self.apply_filters)
        self.f_min.valueChanged.connect(lambda v: (self.f_min_lbl.setText(str(v)), self.apply_filters()))
        self.f_size.valueChanged.connect(self._resize_thumbs)
        self.f_advance.toggled.connect(lambda v: self.settings.setValue("advance", "true" if v else "false"))

    def _build_status(self):
        sb = self.statusBar()
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(320)
        self.progress.setVisible(False)
        self.cancel_btn = QPushButton("Cancelar")
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self.cancel_analysis)
        sb.addPermanentWidget(self.progress)
        sb.addPermanentWidget(self.cancel_btn)

    # ---------- folder / analysis ----------
    def choose_folder(self):
        start = self.settings.value("last_folder", os.path.expanduser("~"))
        d = QFileDialog.getExistingDirectory(self, "Escolha a pasta com as fotos", start)
        if d:
            self.open_folder(d)

    def open_folder(self, folder: str):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait()
        try:
            self.project = Project(folder)
        except OSError as e:
            QMessageBox.warning(self, "PickShot", f"Não foi possível abrir a pasta:\n{e}")
            return
        self.settings.setValue("last_folder", folder)
        self.setWindowTitle(f"PickShot {__version__} — {folder}")
        self.thumbs = PixmapCache()
        if not self.project.files:
            QMessageBox.information(self, "PickShot", "Nenhuma foto (JPG, PNG, TIFF, WEBP) encontrada nesta pasta.")
        self.apply_filters()
        pending = self.project.pending()
        if pending:
            self.start_analysis(pending)
        self._update_actions()

    def start_analysis(self, names: list[str]):
        jobs = [(self.project.path(n), self.project.thumb(n)) for n in names]
        self.worker = AnalysisWorker(jobs, self)
        self.worker.record.connect(self._pending_records.append)
        self.worker.progress.connect(self._on_progress)
        self.worker.done.connect(self._on_analysis_done)
        self.progress.setRange(0, len(jobs))
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.cancel_btn.setVisible(True)
        self.statusBar().showMessage(f"Analisando {len(jobs)} fotos…")
        self._flush_timer.start()
        self.worker.start()
        self._update_actions()

    def cancel_analysis(self):
        if self.worker:
            self.worker.cancel()

    def _on_progress(self, done, total):
        self.progress.setValue(done)
        self.statusBar().showMessage(f"Analisando fotos… {done}/{total}")

    def _flush_records(self):
        if not self._pending_records or not self.project:
            return
        batch, self._pending_records = self._pending_records, []
        names = set()
        for r in batch:
            self.project.add_record(r)
            self.thumbs.drop(self.project.thumb(r["file"]))
            names.add(r["file"])
        self.model.refresh_rows(names)

    def _on_analysis_done(self, finished: bool):
        self._flush_timer.stop()
        self._flush_records()
        self.progress.setVisible(False)
        self.cancel_btn.setVisible(False)
        if self.project:
            self.project.rescore()
            self.project.save_analysis()
            errors = sum(1 for r in self.project.records.values() if "error" in r)
            msg = "Análise concluída." if finished else "Análise cancelada — as fotos já analisadas foram salvas."
            if errors:
                msg += f" {errors} arquivo(s) não puderam ser lidos."
            self.statusBar().showMessage(msg, 8000)
        self.apply_filters()
        self._update_actions()

    # ---------- filtering ----------
    def apply_filters(self):
        if not self.project:
            self.model.set_items(None, [])
            self._update_summary()
            return
        p = self.project
        cur = self.current_name()
        st = self.f_status.currentIndex()
        mn = self.f_min.value()
        min_stars = self.f_stars.currentIndex()
        items = []
        for f in p.files:
            r = p.records.get(f, {})
            s = p.status(f)
            if st == 1 and s != APPROVED or st == 2 and s != REJECTED or st == 3 and s != NONE:
                continue
            if mn and r.get("score", 0) < mn:
                continue
            if self.f_best.isChecked() and r.get("group_rank", 1) != 1:
                continue
            if self.f_flags.isChecked() and not (set(r.get("flags", [])) - {"noface"}):
                continue
            if min_stars and p.stars(f) < min_stars:
                continue
            items.append(f)
        sort = self.f_sort.currentIndex()
        if sort == 0:
            items.sort(key=lambda f: (p.records.get(f, {}).get("time") or 0, p.files.index(f)))
        elif sort == 1:
            items.sort(key=lambda f: -p.records.get(f, {}).get("score", 0))
        elif sort == 2:
            items.sort(key=lambda f: p.records.get(f, {}).get("score", 0))
        self.model.set_items(p, items)
        if items:
            row = items.index(cur) if cur in items else 0
            idx = self.model.index(row)
            self.view.selectionModel().setCurrentIndex(idx, QItemSelectionModel.ClearAndSelect)
            self.view.scrollTo(idx)
        else:
            self.detail.set_record(None, None)
        self._update_summary()

    def _update_summary(self):
        if not self.project:
            self.summary.setText("")
            return
        c = self.project.counts()
        total = len(self.project.files)
        analysed = len(self.project.records)
        groups = len({r.get("group") for r in self.project.records.values()})
        self.summary.setText(
            f"<b>{total}</b> fotos na pasta<br>"
            f"{analysed} analisadas · {groups} sequências<br><br>"
            f"<span style='color:#3ecf6e'>✔ {c[APPROVED]} aprovadas</span><br>"
            f"<span style='color:#e5484d'>✖ {c[REJECTED]} rejeitadas</span><br>"
            f"{c[NONE]} sem marcação<br><br>"
            f"Mostrando {len(self.model.items)}")

    def _resize_thumbs(self, v):
        self.delegate.size = v
        self.settings.setValue("thumb_size", v)
        self.view.setUniformItemSizes(False)
        self.view.setUniformItemSizes(True)
        self.model.layoutChanged.emit()

    # ---------- selection / marking ----------
    def current_name(self) -> str | None:
        idx = self.view.currentIndex()
        return idx.data(FILE_ROLE) if idx.isValid() else None

    def selected_names(self) -> list[str]:
        rows = sorted(i.row() for i in self.view.selectionModel().selectedIndexes())
        names = [self.model.items[r] for r in rows]
        cur = self.current_name()
        return names or ([cur] if cur else [])

    def _on_current(self, cur, _prev):
        self.detail.set_record(self.project, cur.data(FILE_ROLE) if cur.isValid() else None)

    def step(self, delta: int):
        idx = self.view.currentIndex()
        if not idx.isValid():
            return
        row = max(0, min(self.model.rowCount() - 1, idx.row() + delta))
        new = self.model.index(row)
        self.view.selectionModel().setCurrentIndex(new, QItemSelectionModel.ClearAndSelect)
        self.view.scrollTo(new)

    def mark_selected(self, status: str):
        if not self.project:
            return
        names = self.selected_names()
        for n in names:
            self.project.set_status(n, status)
        self.project.save_decisions()
        self.after_marks(set(names))
        if len(names) == 1 and self.f_advance.isChecked() and status:
            self.step(1)

    def star_selected(self, stars: int):
        if not self.project:
            return
        names = self.selected_names()
        for n in names:
            self.project.set_stars(n, stars)
        self.project.save_decisions()
        self.after_marks(set(names))

    def after_marks(self, names: set[str]):
        self.model.refresh_rows(names)
        self.detail.set_record(self.project, self.current_name())
        self._update_summary()

    def handle_mark_key(self, e) -> bool:
        k = e.key()
        if e.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
            return False
        if k == Qt.Key_P:
            self.mark_selected(APPROVED)
        elif k == Qt.Key_X:
            self.mark_selected(REJECTED)
        elif k == Qt.Key_U:
            self.mark_selected(NONE)
        elif Qt.Key_0 <= k <= Qt.Key_5:
            self.star_selected(k - Qt.Key_0)
        else:
            return False
        return True

    def eventFilter(self, obj, e):
        if obj is self.view and e.type() == e.Type.KeyPress:
            if self.handle_mark_key(e):
                return True
            if e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
                self.open_loupe()
                return True
            if e.key() == Qt.Key_C and not e.modifiers():
                self.compare()
                return True
            if e.key() == Qt.Key_G and not e.modifiers():
                self.select_group()
                return True
        return super().eventFilter(obj, e)

    def select_group(self):
        name = self.current_name()
        if not name or not self.project:
            return
        g = self.project.records.get(name, {}).get("group")
        sm = self.view.selectionModel()
        sm.clearSelection()
        for i, n in enumerate(self.model.items):
            if self.project.records.get(n, {}).get("group") == g:
                sm.select(self.model.index(i), QItemSelectionModel.Select)

    # ---------- actions ----------
    def _update_actions(self):
        busy = bool(self.worker and self.worker.isRunning())
        has = bool(self.project and self.project.files)
        self.a_auto.setEnabled(has and not busy and bool(self.project.records))
        self.a_reset.setEnabled(has and not busy)
        self.a_export.setEnabled(has and not busy)
        self.a_compare.setEnabled(has)
        self.a_loupe.setEnabled(has)

    def run_auto(self):
        p = self.project
        if not p:
            return
        dlg = AutoSelectDialog(self, len(p.files), self.settings)
        if dlg.exec() != QDialog.Accepted:
            return
        opt = dlg.options()
        locked = {f for f in p.files if p.is_manual(f)}
        manual_ok = sum(1 for f in locked if p.status(f) == APPROVED)
        if opt.mode == "count":
            opt.count = max(0, opt.count - manual_ok)
        elif opt.mode == "percent":
            opt.mode, opt.count = "count", max(0, round(len(p.files) * opt.percent / 100) - manual_ok)
        chosen = auto_select(list(p.records.values()), opt, locked)
        p.apply_auto(chosen)
        self.apply_filters()
        self.model.refresh_rows()
        c = p.counts()
        self.statusBar().showMessage(
            f"Seleção automática: {c[APPROVED]} aprovadas, {c[REJECTED]} rejeitadas "
            f"({len(locked)} marcações manuais preservadas).", 10000)

    def reset_auto(self):
        if not self.project:
            return
        self.project.clear_auto()
        self.apply_filters()
        self.model.refresh_rows()

    def open_loupe(self):
        if not self.current_name():
            return
        dlg = LoupeDialog(self)
        dlg.showFullScreen()
        dlg.exec()

    def compare(self):
        names = self.selected_names()
        if len(names) < 2:
            # default: compare the current photo with the rest of its burst
            name = self.current_name()
            if not name:
                return
            g = self.project.records.get(name, {}).get("group")
            names = sorted((n for n in self.project.files if self.project.records.get(n, {}).get("group") == g),
                           key=lambda n: -self.project.records[n].get("score", 0))
        if len(names) < 2:
            self.statusBar().showMessage("Selecione 2 a 4 fotos (Ctrl+clique) para comparar.", 5000)
            return
        dlg = CompareDialog(self, names)
        dlg.showMaximized()
        dlg.exec()

    def export(self):
        p = self.project
        if not p:
            return
        names = [f for f in p.files if p.status(f) == APPROVED]
        if not names:
            QMessageBox.information(self, "PickShot", "Nenhuma foto aprovada ainda.")
            return
        start = self.settings.value("export_dir", os.path.dirname(p.folder))
        dest = QFileDialog.getExistingDirectory(self, f"Copiar {len(names)} fotos aprovadas para…", start)
        if not dest:
            return
        if os.path.normcase(os.path.abspath(dest)) == os.path.normcase(p.folder):
            QMessageBox.warning(self, "PickShot", "Escolha uma pasta diferente da pasta original.")
            return
        existing = [n for n in names if os.path.exists(os.path.join(dest, n))]
        if existing and QMessageBox.question(
                self, "PickShot", f"{len(existing)} arquivo(s) com o mesmo nome já existem no destino. Substituir?"
        ) != QMessageBox.Yes:
            return
        self.settings.setValue("export_dir", dest)
        self.exporter = ExportWorker(p, names, dest, self)
        self.exporter.progress.connect(lambda i, t: (self.progress.setRange(0, t), self.progress.setValue(i)))
        self.exporter.done.connect(lambda n, err: self._on_export_done(n, err, dest))
        self.progress.setVisible(True)
        self.statusBar().showMessage("Exportando…")
        self.exporter.start()

    def _on_export_done(self, n: int, err: str, dest: str):
        self.progress.setVisible(False)
        if err:
            QMessageBox.warning(self, "PickShot", f"Erro ao exportar:\n{err}")
            return
        self.statusBar().showMessage(f"{n} fotos copiadas para {dest}", 10000)
        if QMessageBox.question(self, "PickShot", f"{n} fotos copiadas.\nAbrir a pasta?") == QMessageBox.Yes:
            os.startfile(dest)

    def show_help(self):
        QMessageBox.information(self, "Atalhos do PickShot", (
            "P — aprovar\nX — rejeitar\nU — limpar marcação\n0 a 5 — estrelas\n"
            "Espaço / Enter / duplo clique — ampliar\n←/→ — navegar\n"
            "C — comparar (fotos selecionadas ou a sequência da foto atual)\n"
            "G — selecionar a sequência inteira\n"
            "Ctrl+clique / Shift+clique — selecionar várias\n"
            "Ctrl+O — abrir pasta\nCtrl+Shift+A — seleção automática\nCtrl+E — exportar aprovadas"))

    def closeEvent(self, e):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(5000)
        if self.project:
            self.project.save_decisions()
        super().closeEvent(e)
