"""Biblioteca visual inspirada no fluxo do ELIZA Studio."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QFrame, QLabel,
    QLineEdit, QComboBox, QPlainTextEdit, QPushButton, QFileDialog,
    QMessageBox, QScrollArea, QListWidget, QListWidgetItem,
)
from .library import CATEGORIES, save_text, list_texts
from .core import clean_library_text

MAX_BYTES = 2 * 1024 * 1024


class LibraryView(QWidget):
    def __init__(self, folder_field, choose_folder):
        super().__init__()
        self.folder_field = folder_field
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)
        page = QWidget()
        scroll.setWidget(page)
        layout = QVBoxLayout(page)
        layout.setSpacing(14)
        layout.setContentsMargins(8, 8, 8, 12)
        heading = QLabel("Biblioteca de textos", objectName="heading")
        layout.addWidget(heading)
        subtitle = QLabel("Importe ou cole seu conteúdo. Confira a limpeza e salve na biblioteca local.", objectName="muted")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)
        location = QHBoxLayout()
        self.location = QLabel()
        self.location.setWordWrap(True)
        location.addWidget(self.location, 1)
        choose = QPushButton("Escolher pasta de entrada")
        choose.clicked.connect(choose_folder)
        location.addWidget(choose)
        layout.addLayout(location)
        metrics = QHBoxLayout()
        self.total = self.metric(metrics, "Documentos")
        self.cleaned = self.metric(metrics, "Textos limpos")
        self.words = self.metric(metrics, "Palavras")
        layout.addLayout(metrics)

        panel = QFrame(objectName="panel")
        form = QVBoxLayout(panel)
        form.setContentsMargins(20, 16, 20, 16)
        layout.addWidget(panel)
        fields = QGridLayout()
        self.title = QLineEdit()
        self.title.setPlaceholderText("Ex.: Capítulo 01")
        self.category = QComboBox()
        for key, label in CATEGORIES.items():
            self.category.addItem(label, key)
        self.category.setCurrentIndex(self.category.findData("other"))
        fields.addWidget(QLabel("Título"), 0, 0)
        fields.addWidget(QLabel("Categoria"), 0, 1)
        fields.addWidget(self.title, 1, 0)
        fields.addWidget(self.category, 1, 1)
        form.addLayout(fields)
        form.addWidget(QLabel("Origem / obra (opcional)"))
        self.origin = QLineEdit()
        self.origin.setPlaceholderText("Autor, obra ou referência")
        form.addWidget(self.origin)
        form.addWidget(QLabel("Conteúdo original"))
        self.body = QPlainTextEdit()
        self.body.setPlaceholderText("Cole histórias, conversas, artigos ou outros textos aqui...")
        self.body.setMinimumHeight(220)
        form.addWidget(self.body)
        picker = QHBoxLayout()
        load = QPushButton("↑  Escolher arquivo TXT / Markdown", objectName="filePicker")
        load.clicked.connect(self.load_file)
        picker.addWidget(load)
        self.filename = QLabel("Nenhum arquivo escolhido · UTF-8 · até 2 MiB", objectName="muted")
        self.filename.setWordWrap(True)
        picker.addWidget(self.filename, 1)
        form.addLayout(picker)
        actions = QHBoxLayout()
        preview = QPushButton("Visualizar limpeza")
        preview.clicked.connect(self.preview)
        save = QPushButton("Limpar e salvar texto", objectName="primary")
        save.clicked.connect(self.save)
        clear = QPushButton("Limpar campos")
        clear.clicked.connect(self.clear)
        for button in (preview, save, clear):
            actions.addWidget(button)
        actions.addStretch()
        form.addLayout(actions)
        self.status = QLabel("Pronto para importar.", objectName="muted")
        self.status.setWordWrap(True)
        form.addWidget(self.status)
        self.preview_text = QPlainTextEdit()
        self.preview_text.setReadOnly(True)
        self.preview_text.setMinimumHeight(150)
        self.preview_text.hide()
        form.addWidget(self.preview_text)
        hint = QLabel("A limpeza preserva a gramática e remove dados pessoais reconhecidos por regras. O original permanece no arquivo local, sem criptografia; não compartilhe a pasta.", objectName="muted")
        hint.setWordWrap(True)
        form.addWidget(hint)
        layout.addWidget(QLabel("Documentos salvos", objectName="section"))
        self.documents = QListWidget()
        self.documents.setMinimumHeight(130)
        layout.addWidget(self.documents)
        self.body.textChanged.connect(self.invalidate_preview)
        self.category.currentIndexChanged.connect(self.invalidate_preview)
        self.folder_field.textChanged.connect(self.refresh)
        self.refresh()

    @staticmethod
    def metric(layout, name):
        card = QFrame(objectName="panel")
        inner = QVBoxLayout(card)
        inner.addWidget(QLabel(name, objectName="muted"))
        value = QLabel("0", objectName="metric")
        inner.addWidget(value)
        layout.addWidget(card, 1)
        return value

    def refresh(self, *_):
        folder = self.folder_field.text()
        self.location.setText(folder or "Nenhuma pasta de entrada selecionada")
        self.documents.clear()
        entries = list_texts(folder)
        self.total.setText(str(len(entries)))
        self.cleaned.setText(str(sum(x["cleaned"] for x in entries)))
        self.words.setText(str(sum(x["words"] for x in entries)))
        for entry in entries:
            category = CATEGORIES.get(entry["category"], entry["category"])
            state = "Limpo" if entry["cleaned"] else "Original"
            item = QListWidgetItem(f"{entry['title']}\n{category} · {entry['words']} palavras · {state}")
            self.documents.addItem(item)

    def load_file(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Importar texto", "", "Textos (*.txt *.md)")
        if not filename:
            return
        if self.body.toPlainText().strip() and QMessageBox.question(self, "Substituir conteúdo?", "Substituir o texto atual?") != QMessageBox.StandardButton.Yes:
            return
        try:
            path = Path(filename)
            if path.stat().st_size > MAX_BYTES:
                raise ValueError("Arquivo acima de 2 MiB")
            text = path.read_text(encoding="utf-8-sig")
        except (OSError, ValueError):
            QMessageBox.warning(self, "Importação", "Não foi possível ler o arquivo UTF-8 de até 2 MiB.")
            return
        self.body.setPlainText(text)
        self.filename.setText(path.name)
        if not self.title.text().strip():
            self.title.setText(path.stem)

    def invalidate_preview(self, *_):
        self.preview_text.hide()
        self.status.setText("Texto alterado. Pronto para limpar.")

    def cleaned_values(self):
        original = self.body.toPlainText()
        if len(original.encode("utf-8")) > MAX_BYTES:
            raise ValueError("Texto acima de 2 MiB")
        return clean_library_text(original, self.category.currentData())

    def preview(self):
        try:
            records, counts = self.cleaned_values()
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.preview_text.setPlainText("\n\n".join(records))
        self.preview_text.show()
        details = ", ".join(f"{k}: {v}" for k, v in counts.items()) or "nenhum dado reconhecido"
        self.status.setText(f"Prévia: {len(records)} registros · mascaramentos: {details}.")

    def save(self):
        try:
            records, _ = self.cleaned_values()
            save_text(self.folder_field.text(), title=self.title.text(), category=self.category.currentData(),
                      origin=self.origin.text(), text=self.body.toPlainText(), cleaned_records=records)
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc) if isinstance(exc, ValueError) else "Não foi possível salvar na pasta escolhida.")
            return
        self.clear()
        self.refresh()
        self.status.setText("Texto limpo e salvo na biblioteca.")

    def clear(self):
        self.title.clear()
        self.origin.clear()
        self.body.clear()
        self.filename.setText("Nenhum arquivo escolhido · UTF-8 · até 2 MiB")
        self.preview_text.clear()
        self.preview_text.hide()
        self.status.setText("Pronto para importar.")
