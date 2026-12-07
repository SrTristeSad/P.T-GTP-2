"""Extração local de documentos. Sem acesso à rede."""
from html.parser import HTMLParser


class TextHTMLParser(HTMLParser):
    BLOCKS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article", "blockquote"}
    IGNORE = {"script", "style", "head", "noscript", "template", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in self.IGNORE:
            self.hidden.append(tag)
        elif not self.hidden and tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
        elif tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def extract_html(source):
    parser = TextHTMLParser()
    parser.feed(source)
    parser.close()
    return "".join(parser.parts)


def read_document(path):
    ext = path.suffix.lower()
    if ext in {".html", ".htm"}:
        yield extract_html(path.read_text(encoding="utf-8-sig"))
    elif ext == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise ValueError("Instale o extra documents para ler PDF") from exc
        reader = PdfReader(path)
        if reader.is_encrypted:
            raise ValueError("PDF criptografado não suportado")
        text = "\n\n".join(page.extract_text() or "" for page in reader.pages)
        if not text.strip():
            raise ValueError("PDF sem camada textual; OCR ainda não suportado")
        yield text
    elif ext == ".docx":
        try:
            from docx import Document
        except ImportError as exc:
            raise ValueError("Instale o extra documents para ler DOCX") from exc
        document = Document(path)
        parts = []
        for block in document.iter_inner_content():
            if hasattr(block, "rows"):
                parts.extend("\t".join(cell.text for cell in row.cells) for row in block.rows)
            else:
                parts.append(block.text)
        yield "\n\n".join(parts)
    else:
        raise ValueError("Documento não suportado")
