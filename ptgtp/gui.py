"""Interface desktop do P.T-GTP-2. O processamento ocorre fora da thread gráfica."""
import sys
from pathlib import Path
from threading import Event

from PySide6.QtCore import QObject, QThread, Signal, Slot, Qt, QUrl, QSettings
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QMainWindow, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)
from .core import prepare, ProcessingCancelled, SUPPORTED
from .library import CATEGORIES, save_text

STYLE = """
QMainWindow, QWidget#root { background: #f2f5fa; color: #17233a; }
QFrame#panel { background: white; border: 1px solid #dce3ee; border-radius: 12px; }
QLabel#heading { font-size: 26px; font-weight: 700; color: #17233a; }
QLabel#section { font-size: 15px; font-weight: 700; }
QLabel#muted { color: #56667f; }
QPushButton { background: white; color: #233651; border: 1px solid #c8d3e4;
    padding: 8px 13px; border-radius: 6px; }
QPushButton:hover { background: #e7edf8; }
QPushButton#primary { background: #2455b8; color: white; font-weight: 700; border: none; }
QPushButton:disabled { background: #e6eaf0; color: #8791a1; }
QLineEdit, QListWidget, QPlainTextEdit, QSpinBox { background: white;
    color: #17233a; border: 1px solid #c8d3e4; border-radius: 5px; padding: 5px; }
QProgressBar { border: 1px solid #c8d3e4; border-radius: 5px; text-align: center; }
QProgressBar::chunk { background: #2455b8; border-radius: 4px; }
"""


class Worker(QObject):
    progress = Signal(int, int)
    completed = Signal(object)
    failed = Signal(str)
    stopped = Signal()
    finished = Signal()

    def __init__(self, sources, output, options):
        super().__init__()
        self.sources, self.output, self.options = sources, output, options
        self.cancel_event = Event()

    @Slot()
    def run(self):
        try:
            report = prepare(self.sources, self.output, **self.options,
                             progress=self.progress.emit, cancelled=self.cancel_event.is_set)
            self.completed.emit(report)
        except ProcessingCancelled:
            self.stopped.emit()
        except FileExistsError:
            self.failed.emit("Já existe um arquivo de saída. Escolha outro nome ou outra pasta.")
        except PermissionError:
            self.failed.emit("Sem permissão para acessar a entrada ou gravar a saída.")
        except ValueError:
            self.failed.emit("Entrada ou configuração inválida. Confira os formatos, os campos JSON/CSV, a camada textual do PDF e a quantidade de fontes independentes.")
        except Exception as exc:
            self.failed.emit("Falha no processamento: " + type(exc).__name__)
        finally:
            self.finished.emit()


class TextDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Adicionar texto à biblioteca")
        self.resize(680, 570)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.title = QLineEdit()
        self.category = QComboBox()
        for key, label in CATEGORIES.items():
            self.category.addItem(label, key)
        self.category.setCurrentIndex(self.category.findData("other"))
        self.origin = QLineEdit()
        self.origin.setPlaceholderText("Opcional: fonte, autor ou referência")
        form.addRow("Título:", self.title)
        form.addRow("O que é este texto?", self.category)
        form.addRow("Origem:", self.origin)
        layout.addLayout(form)
        self.body = QPlainTextEdit()
        self.body.setPlaceholderText("Cole aqui histórias, conversas, artigos ou outros textos...")
        layout.addWidget(self.body, 1)
        load = QPushButton("Carregar TXT ou Markdown")
        load.clicked.connect(self.load_text)
        layout.addWidget(load)
        hint = QLabel("O texto original será salvo na pasta de entrada. A limpeza acontece ao preparar o dataset.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Salvar texto")
        buttons.accepted.connect(self.validate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def load_text(self):
        path, _ = QFileDialog.getOpenFileName(self, "Carregar texto", "", "Texto (*.txt *.md)")
        if not path:
            return
        if self.body.toPlainText().strip() and QMessageBox.question(self, "Substituir texto?", "Substituir o conteúdo atual pelo arquivo?") != QMessageBox.StandardButton.Yes:
            return
        try:
            body = Path(path).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            QMessageBox.warning(self, "Erro", "Não foi possível ler o arquivo como UTF-8.")
            return
        self.body.setPlainText(body)
        if not self.title.text().strip():
            self.title.setText(Path(path).stem)

    def validate(self):
        if not self.title.text().strip() or not self.body.toPlainText().strip():
            QMessageBox.warning(self, "Dados incompletos", "Informe título e texto.")
            return
        self.accept()

    def values(self):
        return dict(title=self.title.text(), category=self.category.currentData(),
                    origin=self.origin.text(), text=self.body.toPlainText())


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("P.T-GTP-2 | Studio de datasets")
        self.resize(1020, 700)
        self.setMinimumSize(760, 570)
        self.thread = self.worker = None
        self.output_file = None
        self.settings = QSettings("P.T-GTP-2", "Studio")
        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(QLabel("P.T-GTP-2 Studio", objectName="heading"))
        layout.addWidget(QLabel("Prepare dados de treinamento localmente, sem comandos.", objectName="muted"))
        columns = QHBoxLayout()
        layout.addLayout(columns, 1)

        left, left_layout = self.panel("1  ·  Arquivos de entrada")
        columns.addWidget(left, 1)
        left_layout.addWidget(QLabel("Pasta de entrada da biblioteca:"))
        self.input_folder = QLineEdit()
        self.input_folder.setReadOnly(True)
        self.input_folder.setPlaceholderText("Escolha uma pasta de entrada")
        self.input_folder.setText(self.settings.value("input_folder", "", type=str))
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.input_folder, 1)
        choose_folder = QPushButton("Escolher")
        choose_folder.clicked.connect(self.add_folder)
        folder_row.addWidget(choose_folder)
        clear_folder = QPushButton("Limpar")
        clear_folder.clicked.connect(self.clear_folder)
        folder_row.addWidget(clear_folder)
        left_layout.addLayout(folder_row)
        add_text = QPushButton("+ Adicionar texto")
        add_text.clicked.connect(self.add_text)
        left_layout.addWidget(add_text)
        left_layout.addWidget(QLabel("Arquivos individuais adicionais (opcional):"))
        self.sources = QListWidget()
        self.sources.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        left_layout.addWidget(self.sources, 1)
        buttons = QHBoxLayout()
        for label, callback in [("Adicionar arquivos", self.add_files),
                                ("Remover", self.remove_selected)]:
            button = QPushButton(label)
            button.clicked.connect(callback)
            buttons.addWidget(button)
        left_layout.addLayout(buttons)
        left_layout.addWidget(QLabel("TXT · PDF · DOCX · HTML · JSON · JSONL · CSV", objectName="muted"))

        right, right_layout = self.panel("2  ·  Configuração")
        columns.addWidget(right, 1)
        self.privacy = QCheckBox("Mascarar CPF, e-mail, telefone e URLs")
        self.privacy.setChecked(True)
        self.whatsapp = QCheckBox("Interpretar TXT externos como exportações do WhatsApp")
        self.split = QCheckBox("Separar treinamento e validação por fonte")
        self.fraction = QSpinBox()
        self.fraction.setRange(1, 99)
        self.fraction.setValue(10)
        self.fraction.setSuffix(" %")
        self.fraction.setEnabled(False)
        self.split.toggled.connect(self.fraction.setEnabled)
        self.field = QLineEdit("text")
        for control in (self.privacy, self.whatsapp, self.split):
            right_layout.addWidget(control)
        form = QFormLayout()
        form.addRow("Validação:", self.fraction)
        form.addRow("Campo JSON/CSV:", self.field)
        right_layout.addLayout(form)
        warning = QLabel("A proteção de privacidade é heurística. Nomes e endereços podem permanecer; revise antes de treinar ou compartilhar.", objectName="muted")
        warning.setWordWrap(True)
        right_layout.addWidget(warning)
        right_layout.addStretch()
        self.destination = QLineEdit()
        self.destination.setReadOnly(True)
        self.destination.setPlaceholderText("Escolha onde salvar o dataset")
        dest = QHBoxLayout()
        dest.addWidget(self.destination, 1)
        choose = QPushButton("Escolher")
        choose.clicked.connect(self.choose_output)
        dest.addWidget(choose)
        right_layout.addWidget(QLabel("3  ·  Arquivo de saída", objectName="section"))
        right_layout.addLayout(dest)
        self.panels = (left, right)

        bottom, bottom_layout = self.panel("4  ·  Processamento")
        layout.addWidget(bottom)
        actions = QHBoxLayout()
        self.start = QPushButton("Preparar dataset", objectName="primary")
        self.start.clicked.connect(self.start_job)
        self.cancel = QPushButton("Cancelar")
        self.cancel.clicked.connect(self.cancel_job)
        self.cancel.setEnabled(False)
        self.open_folder = QPushButton("Abrir pasta de saída")
        self.open_folder.setEnabled(False)
        self.open_folder.clicked.connect(self.open_output)
        actions.addWidget(self.start, 1)
        actions.addWidget(self.cancel)
        actions.addWidget(self.open_folder)
        bottom_layout.addLayout(actions)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        bottom_layout.addWidget(self.bar)
        self.status = QLabel("Pronto para importar os dados.", objectName="muted")
        bottom_layout.addWidget(self.status)
        self.summary = QPlainTextEdit()
        self.summary.setReadOnly(True)
        self.summary.setMaximumHeight(115)
        self.summary.setPlaceholderText("O relatório de processamento aparecerá aqui.")
        bottom_layout.addWidget(self.summary)

    @staticmethod
    def panel(title):
        panel = QFrame(objectName="panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.addWidget(QLabel(title, objectName="section"))
        return panel, layout

    def add_paths(self, paths):
        current = {self.sources.item(i).text() for i in range(self.sources.count())}
        for path in paths:
            if path and path not in current:
                self.sources.addItem(path)
                current.add(path)

    def add_files(self):
        patterns = " ".join("*" + ext for ext in sorted(SUPPORTED))
        files, _ = QFileDialog.getOpenFileNames(self, "Selecionar arquivos", "", f"Documentos ({patterns})")
        self.add_paths(files)

    def add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Escolher pasta de entrada", self.input_folder.text())
        if folder:
            self.input_folder.setText(folder)
            self.settings.setValue("input_folder", folder)

    def clear_folder(self):
        self.input_folder.clear()
        self.settings.remove("input_folder")

    def add_text(self):
        if not self.input_folder.text():
            self.add_folder()
        if not self.input_folder.text():
            return
        dialog = TextDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            save_text(self.input_folder.text(), **dialog.values())
        except (OSError, ValueError):
            QMessageBox.warning(self, "Falha", "Não foi possível salvar na pasta de entrada.")
            return
        self.status.setText("Texto salvo na biblioteca. Será incluído na próxima preparação.")
        QMessageBox.information(self, "Texto salvo", "O texto foi adicionado à pasta de entrada.")

    def remove_selected(self):
        for item in self.sources.selectedItems():
            self.sources.takeItem(self.sources.row(item))

    def choose_output(self):
        filename, _ = QFileDialog.getSaveFileName(self, "Salvar dataset", "treino.jsonl", "JSON Lines (*.jsonl)")
        if filename:
            if not filename.lower().endswith(".jsonl"):
                filename += ".jsonl"
            self.destination.setText(filename)

    @Slot()
    def start_job(self):
        if self.thread is not None:
            return
        if (not self.sources.count() and not self.input_folder.text()) or not self.destination.text() or not self.field.text().strip():
            QMessageBox.warning(self, "Dados incompletos", "Selecione a entrada, a saída e informe o campo textual.")
            return
        sources = [self.sources.item(i).text() for i in range(self.sources.count())]
        if self.input_folder.text():
            sources.insert(0, self.input_folder.text())
        output = Path(self.destination.text())
        validation = output.with_name(output.stem + ".validacao.jsonl") if self.split.isChecked() else None
        if output.exists() or (validation and validation.exists()):
            QMessageBox.warning(self, "Arquivo existente", "Escolha um novo nome para evitar sobrescrever arquivos.")
            return
        options = dict(field=self.field.text().strip(), whatsapp=self.whatsapp.isChecked(),
                       privacy=self.privacy.isChecked(), validation_output=validation,
                       validation_fraction=self.fraction.value() / 100)
        self.output_file = output
        self.summary.clear()
        self.open_folder.setEnabled(False)
        self.bar.setRange(0, 0)
        self.status.setText("Localizando arquivos...")
        for panel in self.panels:
            panel.setEnabled(False)
        self.start.setEnabled(False)
        self.cancel.setEnabled(True)
        self.thread = QThread(self)
        self.worker = Worker(sources, output, options)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.on_progress)
        self.worker.completed.connect(self.on_completed)
        self.worker.failed.connect(self.on_failed)
        self.worker.stopped.connect(self.on_stopped)
        self.worker.finished.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.on_finished)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.start()

    @Slot(int, int)
    def on_progress(self, done, total):
        self.bar.setRange(0, total)
        self.bar.setValue(done)
        self.status.setText(f"Arquivos processados: {done} de {total}")

    @Slot(object)
    def on_completed(self, report):
        lines = [f"Arquivos: {report['files']}  |  Registros aceitos: {report['accepted']}",
                 f"Duplicados: {report['duplicates']}  |  Vazios: {report['empty']}",
                 "Mascaramentos: " + (", ".join(f"{k}: {v}" for k, v in report["redactions"].items()) or "nenhum")]
        if "split" in report:
            lines.append(f"Treino: {report['split']['train']}  |  Validação: {report['split']['validation']}")
        self.summary.setPlainText("\n".join(lines))
        self.status.setText("Concluído. Revise o dataset antes de utilizá-lo.")
        self.open_folder.setEnabled(True)

    @Slot(str)
    def on_failed(self, message):
        self.status.setText("Processamento interrompido.")
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.summary.setPlainText(message)

    @Slot()
    def on_stopped(self):
        self.on_failed("Cancelado. As saídas parciais desta execução foram removidas.")

    @Slot()
    def on_finished(self):
        self.thread = self.worker = None
        for panel in self.panels:
            panel.setEnabled(True)
        self.start.setEnabled(True)
        self.cancel.setEnabled(False)

    def cancel_job(self):
        if self.worker is not None:
            self.worker.cancel_event.set()
            self.cancel.setEnabled(False)
            self.status.setText("Cancelando após a operação atual...")

    def open_output(self):
        if self.output_file:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output_file.parent.resolve())))

    def closeEvent(self, event):
        if self.thread is not None:
            self.cancel_job()
            event.ignore()
        else:
            event.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = Window()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
