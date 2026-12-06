"""Biblioteca visual inspirada no fluxo do ELIZA Studio."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QFrame, QLabel,
    QLineEdit, QComboBox, QCheckBox, QPlainTextEdit, QPushButton, QFileDialog,
    QMessageBox, QScrollArea, QListWidget, QListWidgetItem,
)
from .library import CATEGORIES, save_text, list_texts, open_text, delete_text
from .documents import read_document
from .core import clean_library_text

MAX_BYTES = 2 * 1024 * 1024


class LibraryView(QWidget):
    def __init__(self, folder_field, choose_folder, hardware_options=None):
        super().__init__()
        self.folder_field = folder_field
        self.hardware_options = hardware_options or (lambda: {})
        self.editing = None
        self.entries = []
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
        load = QPushButton("↑  Escolher arquivo", objectName="filePicker")
        load.clicked.connect(self.load_file)
        picker.addWidget(load)
        self.filename = QLabel("TXT, Markdown, HTML, PDF e DOCX · até 2 MiB", objectName="muted")
        self.filename.setWordWrap(True)
        picker.addWidget(self.filename, 1)
        form.addLayout(picker)
        self.neural = QCheckBox("Usar análise neural local com PyTorch")
        self.neural.setChecked(True)
        self.neural.toggled.connect(self.invalidate_preview)
        form.addWidget(self.neural)
        actions = QHBoxLayout()
        preview = QPushButton("Visualizar limpeza")
        preview.clicked.connect(self.preview)
        self.save_button = QPushButton("Limpar e salvar texto", objectName="primary")
        self.save_button.clicked.connect(self.save)
        clear = QPushButton("Limpar campos")
        clear.clicked.connect(self.confirm_clear)
        for button in (preview, self.save_button, clear):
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
        hint = QLabel("A limpeza combina regras e análise neural local. Alertas de privacidade exigem revisão; não garantimos anonimização. O original permanece no arquivo local, sem criptografia; não compartilhe a pasta.", objectName="muted")
        hint.setWordWrap(True)
        form.addWidget(hint)
        layout.addWidget(QLabel("Documentos salvos", objectName="section"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Pesquisar por título ou categoria...")
        self.search.textChanged.connect(self.render_list)
        layout.addWidget(self.search)
        self.documents = QListWidget()
        self.documents.setMinimumHeight(130)
        layout.addWidget(self.documents)
        doc_actions = QHBoxLayout()
        edit = QPushButton("Abrir / revisar")
        edit.clicked.connect(self.edit_document)
        remove = QPushButton("Excluir documento")
        remove.clicked.connect(self.remove_document)
        doc_actions.addWidget(edit)
        doc_actions.addWidget(remove)
        doc_actions.addStretch()
        layout.addLayout(doc_actions)
        self.documents.itemDoubleClicked.connect(self.edit_document)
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
        self.entries = entries
        self.render_list()

    def render_list(self, *_):
        self.documents.clear()
        query = self.search.text().strip().casefold()
        for entry in self.entries:
            category = CATEGORIES.get(entry["category"], entry["category"])
            if query and query not in (entry["title"] + " " + category).casefold():
                continue
            state = "Limpo" if entry["cleaned"] else "Original"
            item = QListWidgetItem(f"{entry['title']}\n{category} · {entry['words']} palavras · {state}")
            item.setData(Qt.ItemDataRole.UserRole, entry["id"])
            self.documents.addItem(item)

    def selected_id(self):
        item = self.documents.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def confirm_discard(self):
        if not (self.title.text().strip() or self.origin.text().strip() or self.body.toPlainText().strip()):
            return True
        return QMessageBox.question(self, "Descartar campos?", "Descartar o conteúdo atual do formulário?") == QMessageBox.StandardButton.Yes

    def confirm_clear(self):
        if self.confirm_discard():
            self.clear()

    def edit_document(self, *_):
        document_id = self.selected_id()
        if not document_id or not self.confirm_discard():
            return
        folder = self.folder_field.text()
        try:
            value = open_text(folder, document_id)
        except (OSError, ValueError):
            self.status.setText("Não foi possível abrir o documento.")
            return
        self.clear()
        self.editing = (Path(folder).resolve(), document_id, value["revision"])
        self.title.setText(value["title"])
        self.origin.setText(value["origin"])
        self.category.setCurrentIndex(self.category.findData(value["category"]))
        self.body.setPlainText(value["text"])
        self.filename.setText("Documento da biblioteca")
        self.save_button.setText("Limpar e salvar alterações")
        self.preview()
        self.title.setFocus()

    def remove_document(self):
        document_id = self.selected_id()
        if not document_id:
            return
        folder = self.folder_field.text()
        try:
            value = open_text(folder, document_id)
            if QMessageBox.question(self, "Excluir documento", "Excluir permanentemente este registro da biblioteca? Arquivos externos e datasets exportados não serão alterados.") != QMessageBox.StandardButton.Yes:
                return
            delete_text(folder, document_id, value["revision"])
        except (OSError, ValueError):
            self.status.setText("Não foi possível excluir o documento.")
            return
        if self.editing and self.editing[:2] == (Path(folder).resolve(), document_id):
            self.clear()
        self.refresh()
        self.status.setText("Documento excluído.")

    def load_file(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Importar texto", "", "Documentos (*.txt *.md *.html *.htm *.pdf *.docx)")
        if not filename:
            return
        if not self.confirm_discard():
            return
        try:
            path = Path(filename)
            if path.stat().st_size > MAX_BYTES:
                raise ValueError("Arquivo acima de 2 MiB")
            text = path.read_text(encoding="utf-8-sig") if path.suffix.lower() in {".txt", ".md"} else "\n\n".join(read_document(path))
            if not text.strip() or len(text.encode("utf-8")) > MAX_BYTES:
                raise ValueError("Texto vazio ou acima de 2 MiB")
        except Exception:
            QMessageBox.warning(self, "Importação", "Não foi possível extrair texto. Confira o formato, o limite de 2 MiB e se o PDF possui texto selecionável.")
            return
        self.clear()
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
        return clean_library_text(original, self.category.currentData(), neural=self.neural.isChecked(), **self.hardware_options())

    def preview(self):
        try:
            records, counts = self.cleaned_values()
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.preview_text.setPlainText("\n\n".join(records))
        self.preview_text.show()
        details = ", ".join(f"{k}: {v}" for k, v in counts.items()) or "nenhuma ocorrência reconhecida"
        self.status.setText(f"Prévia: {len(records)} registros · ocorrências: {details}.")

    def save(self):
        try:
            records, counts = self.cleaned_values()
            options = {}
            if self.editing:
                folder, document_id, revision = self.editing
                if not self.folder_field.text() or Path(self.folder_field.text()).resolve() != folder:
                    raise ValueError("A pasta mudou. Volte à pasta original ou limpe os campos.")
                options = dict(document_id=document_id, expected_revision=revision)
            save_text(self.folder_field.text(), title=self.title.text(), category=self.category.currentData(),
                      origin=self.origin.text(), text=self.body.toPlainText(), cleaned_records=records, **options)
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc) if isinstance(exc, ValueError) else "Não foi possível salvar na pasta escolhida.")
            return
        self.clear()
        self.refresh()
        warnings = counts.get("alerta_privacidade_neural", 0)
        self.status.setText(f"Texto limpo e salvo. {warnings} alerta(s) neural(is) de privacidade; revise antes de exportar." if warnings else "Texto limpo e salvo na biblioteca.")

    def clear(self):
        self.editing = None
        self.save_button.setText("Limpar e salvar texto")
        self.title.clear()
        self.origin.clear()
        self.body.clear()
        self.filename.setText("Nenhum arquivo escolhido · UTF-8 · até 2 MiB")
        self.preview_text.clear()
        self.preview_text.hide()
        self.status.setText("Pronto para importar.")
