"""Interface desktop do P.T-GTP-2. O processamento ocorre fora da thread gráfica."""
import sys
from pathlib import Path
from threading import Event

from PySide6.QtCore import QObject, QThread, Signal, Slot, Qt, QUrl, QSettings
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QMainWindow, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)
from .core import prepare, ProcessingCancelled, SUPPORTED
from .library_view import LibraryView
from .library import CATEGORIES
from .tokenization import PROFILES
from .hardware import available_devices, DeviceError

STYLE = """
QMainWindow, QWidget#root { background: #f2f5fa; color: #17233a; }
QFrame#panel { background: white; border: 1px solid #dce3ee; border-radius: 12px; }
QLabel#heading { font-size: 26px; font-weight: 700; color: #17233a; }
QLabel#section { font-size: 15px; font-weight: 700; }
QLabel#muted { color: #56667f; }
QLabel#metric { font-size: 26px; font-weight: 700; color: #17233a; }
QPushButton#filePicker { border: 1px dashed #9caec6; padding: 12px 16px; }
QTabWidget::pane { border: 0; }
QTabBar::tab { padding: 12px 22px; color: #56667f; background: #f2f5fa; }
QTabBar::tab:selected { color: #2455b8; background: #e7edf8; border-bottom: 2px solid #2455b8; }
QComboBox { background: white; color: #17233a; border: 1px solid #c8d3e4; border-radius: 5px; padding: 6px; }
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
        except DeviceError as exc:
            self.failed.emit(str(exc))
        except ValueError:
            self.failed.emit("Entrada ou configuração inválida. Confira os formatos, os campos JSON/CSV, a camada textual do PDF e a quantidade de fontes independentes e o limite de 16 Mi caracteres por registro (divida documentos muito grandes).")
        except Exception as exc:
            self.failed.emit("Falha no processamento: " + type(exc).__name__)
        finally:
            self.finished.emit()


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("P.T-GTP-2 | Studio de datasets")
        self.resize(1020, 700)
        self.setMinimumSize(760, 570)
        self.thread = self.worker = None
        self.output_file = None
        self.export_profile = 'text'
        self.tokenizer_path = None
        self.max_tokens = 2048
        self.neural_device = "cpu"
        self.neural_batch_size = 128
        self.settings = QSettings("P.T-GTP-2", "Studio")
        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(QLabel("P.T-GTP-2 Studio", objectName="heading"))
        layout.addWidget(QLabel("Prepare dados de treinamento localmente, sem comandos.", objectName="muted"))
        hardware_row = QHBoxLayout()
        hardware_row.addStretch()
        self.hardware_button = QPushButton("Processamento: CPU")
        self.hardware_button.clicked.connect(self.choose_hardware)
        hardware_row.addWidget(self.hardware_button)
        layout.addLayout(hardware_row)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        preparation = QWidget()
        prep_layout = QVBoxLayout(preparation)
        columns = QHBoxLayout()
        prep_layout.addLayout(columns, 1)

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
        left_layout.addWidget(QLabel("TXT · MD · PDF · DOCX · HTML · JSON · JSONL · CSV", objectName="muted"))

        right, right_layout = self.panel("2  ·  Configuração")
        columns.addWidget(right, 1)
        self.privacy = QCheckBox("Mascarar dados pessoais e credenciais")
        self.privacy.setChecked(True)
        self.whatsapp = QCheckBox("Interpretar TXT externos como exportações do WhatsApp")
        self.advanced = QCheckBox("Limpeza inteligente com PyTorch")
        self.advanced.setChecked(True)
        self.near_duplicates = QCheckBox("Remover textos quase idênticos")
        self.near_duplicates.setToolTip("Compara textos longos por similaridade lexical. Desative para preservar versões semelhantes.")
        self.quality = QCheckBox("Gerar relatório de qualidade")
        self.quality.setChecked(True)
        self.quality.setToolTip("Identifica registros para revisão, sem descartá-los.")
        self.category = QComboBox()
        for key, label in CATEGORIES.items():
            if key != "whatsapp":
                self.category.addItem(label, key)
        self.category.setCurrentIndex(self.category.findData("other"))
        self.split = QCheckBox("Separar treinamento e validação por fonte")
        self.fraction = QSpinBox()
        self.fraction.setRange(1, 99)
        self.fraction.setValue(10)
        self.fraction.setSuffix(" %")
        self.fraction.setEnabled(False)
        self.split.toggled.connect(self.fraction.setEnabled)
        self.field = QLineEdit("text")
        for control in (self.privacy, self.whatsapp, self.advanced, self.near_duplicates, self.quality, self.split):
            right_layout.addWidget(control)
        form = QFormLayout()
        form.addRow("Categoria dos arquivos externos:", self.category)
        form.addRow("Validação:", self.fraction)
        form.addRow("Campo JSON/CSV:", self.field)
        right_layout.addLayout(form)
        warning = QLabel("Escolha a categoria dos arquivos externos. A biblioteca mantém suas próprias categorias. O detector utiliza campos e contexto explícito. Dados pessoais podem permanecer; revise antes de treinar.", objectName="muted")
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
        self.profile_button = QPushButton(PROFILES[self.export_profile])
        self.profile_button.clicked.connect(self.choose_profile)
        right_layout.addWidget(self.profile_button)
        right_layout.addLayout(dest)
        self.panels = (left, right)

        bottom, bottom_layout = self.panel("4  ·  Processamento")
        prep_layout.addWidget(bottom)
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
        self.library = LibraryView(self.input_folder, self.add_folder, hardware_options=self.hardware_options)
        self.tabs.addTab(self.library, "Biblioteca de textos")
        self.tabs.addTab(preparation, "Preparar dataset")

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

    def remove_selected(self):
        for item in self.sources.selectedItems():
            self.sources.takeItem(self.sources.row(item))

    def hardware_options(self):
        return {"device": self.neural_device, "batch_size": self.neural_batch_size}

    def choose_hardware(self):
        if self.thread is not None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Dispositivo de processamento")
        dialog.resize(520, 200)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        devices = QComboBox()
        try:
            detected = available_devices()
        except DeviceError as exc:
            QMessageBox.warning(self, "PyTorch", str(exc))
            return
        for key, label in detected:
            devices.addItem(label, key)
        current = devices.findData(self.neural_device)
        if current < 0:
            devices.addItem("Dispositivo anterior indisponível — escolha outro", self.neural_device)
            current = devices.count() - 1
        devices.setCurrentIndex(current)
        batch = QSpinBox()
        batch.setRange(1, 4096)
        batch.setValue(self.neural_batch_size)
        form.addRow("Dispositivo neural:", devices)
        form.addRow("Linhas por lote:", batch)
        layout.addLayout(form)
        note = QLabel("CPU recomendada para este modelo pequeno. As GPUs dependem do runtime instalado e dos drivers. O processamento não troca automaticamente de dispositivo.")
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        def accept():
            if devices.currentData() not in dict(detected):
                QMessageBox.warning(dialog, "Dispositivo indisponível", "Selecione um dispositivo detectado.")
                return
            dialog.accept()
        buttons.accepted.connect(accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.neural_device = devices.currentData()
            self.neural_batch_size = batch.value()
            self.hardware_button.setText("Processamento: " + devices.currentText())

    def choose_profile(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Perfil de exportação")
        dialog.resize(520, 220)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        profile = QComboBox()
        for key, label in PROFILES.items():
            profile.addItem(label, key)
        profile.setCurrentIndex(profile.findData(self.export_profile))
        path = QLineEdit(self.tokenizer_path or "")
        path.setReadOnly(True)
        path.setPlaceholderText("tokenizer.json do modelo")
        choose = QPushButton("Escolher")
        def select_tokenizer():
            filename, _ = QFileDialog.getOpenFileName(dialog, "Selecionar tokenizer local", "", "Tokenizer (*.json)")
            if filename:
                path.setText(filename)
        choose.clicked.connect(select_tokenizer)
        row = QHBoxLayout()
        row.addWidget(path, 1)
        row.addWidget(choose)
        limit = QSpinBox()
        limit.setRange(2, 131072)
        limit.setValue(self.max_tokens)
        def sync(*_):
            enabled = profile.currentData() == "tokens"
            for control in (path, choose, limit):
                control.setEnabled(enabled)
        profile.currentIndexChanged.connect(sync)
        sync()
        form.addRow("Formato:", profile)
        form.addRow("Tokenizer local:", row)
        form.addRow("Tokens por sequência:", limit)
        layout.addLayout(form)
        note = QLabel("Use o tokenizer do modelo de destino. O Studio não baixa modelos, não adiciona tokens especiais e não trunca o texto.")
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        def accept():
            if profile.currentData() == "tokens" and not path.text():
                QMessageBox.warning(dialog, "Tokenizer necessário", "Escolha o tokenizer.json local.")
                return
            dialog.accept()
        buttons.accepted.connect(accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.export_profile = profile.currentData()
            self.tokenizer_path = path.text() or None
            self.max_tokens = limit.value()
            self.profile_button.setText(PROFILES[self.export_profile])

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
        quality = output.with_name(output.stem + ".qualidade.jsonl") if self.quality.isChecked() else None
        manifest = output.with_name(output.stem + ".manifest.json") if self.export_profile == "tokens" else None
        if output.exists() or (validation and validation.exists()) or (quality and quality.exists()) or (manifest and manifest.exists()):
            QMessageBox.warning(self, "Arquivo existente", "Escolha um novo nome para evitar sobrescrever arquivos.")
            return
        options = dict(field=self.field.text().strip(), whatsapp=self.whatsapp.isChecked(),
                       privacy=self.privacy.isChecked(), validation_output=validation,
                       validation_fraction=self.fraction.value() / 100,
                       advanced=self.advanced.isChecked(), category=self.category.currentData(),
                       near_duplicates=self.near_duplicates.isChecked(), quality_report=quality,
                       quality_neural=self.advanced.isChecked(), profile=self.export_profile,
                       tokenizer_path=self.tokenizer_path, max_tokens=self.max_tokens, **self.hardware_options())
        self.output_file = output
        self.summary.clear()
        self.open_folder.setEnabled(False)
        self.bar.setRange(0, 0)
        self.status.setText("Localizando arquivos...")
        for panel in self.panels:
            panel.setEnabled(False)
        self.hardware_button.setEnabled(False)
        self.tabs.setTabEnabled(0, False)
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
        if report.get("neural_device"):
            lines.append("Dispositivo neural: " + report["neural_device"])
        if report.get("profile") == "tokens":
            lines.append(f"Sequências: {sum(report['output_rows'].values())} | Tokens: {sum(report['tokens'].values())}")
            lines.append("Manifesto do tokenizer salvo ao lado do dataset.")
        if report.get("near_enabled"):
            lines.append(f"Quase duplicados: {report['near_duplicates']}")
        if report["cross_split_duplicates"]:
            lines.append(f"Duplicatas entre treino e validação: {report['cross_split_duplicates']}")
        if report.get("advanced"):
            lines.append("Limpeza: " + (", ".join(f"{k}: {v}" for k, v in report["cleanup"].items()) or "nenhuma ocorrência"))
        if "quality" in report:
            q = report["quality"]
            lines.append(f"Qualidade: {q['reviewed']} avaliados | {q['flagged']} com alertas | {q['words']} palavras")
            lines.append("Relatório de qualidade salvo junto ao dataset (JSONL).")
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
        self.hardware_button.setEnabled(True)
        self.tabs.setTabEnabled(0, True)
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
