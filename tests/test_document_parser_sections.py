# -*- coding: utf-8 -*-
from pathlib import Path
import xml.etree.ElementTree as ET

from docx import Document

from src.services.document_parser import DocumentParser


def test_docx_parser_splits_numbered_sections_and_preserves_tables(tmp_path: Path):
    docx_path = tmp_path / "supply_contract.docx"
    doc = Document()
    doc.add_paragraph("ДОГОВОР ПОСТАВКИ № 1")
    doc.add_paragraph("ООО «Поставщик» и ООО «Покупатель» заключили договор.")
    doc.add_paragraph("1. Предмет договора")
    doc.add_paragraph("1.1. Поставщик поставляет зерно.")
    doc.add_paragraph("2. Цена договора")
    doc.add_paragraph("2.1. Цена определяется в счете.")
    doc.add_paragraph("8. Реквизиты и подписи сторон")
    table = doc.add_table(rows=2, cols=2)
    table.rows[0].cells[0].text = "Продавец: ООО «Поставщик»"
    table.rows[0].cells[1].text = "Покупатель: ООО «Покупатель»"
    table.rows[1].cells[0].text = "ИНН 1234567890"
    table.rows[1].cells[1].text = "ИНН 0987654321"
    doc.save(docx_path)

    parser = DocumentParser()
    xml_content = parser.parse(str(docx_path))
    root = ET.fromstring(xml_content)

    clause_titles = [(clause.findtext("title") or "").strip() for clause in root.findall(".//clauses/clause")]
    assert clause_titles[:4] == [
        "Преамбула",
        "1. Предмет договора",
        "2. Цена договора",
        "8. Реквизиты и подписи сторон",
    ]

    cells = ["".join(cell.itertext()).strip() for cell in root.findall(".//tables/table/row/cell")]
    assert "Продавец: ООО «Поставщик»" in cells
    assert "ИНН 0987654321" in cells


def _parsed_dates(tmp_path, lines):
    path = tmp_path / "dates.docx"
    doc = Document()
    for line in lines:
        doc.add_paragraph(line)
    doc.save(path)
    root = ET.fromstring(DocumentParser().parse(str(path)))
    return {element.tag: element.text for element in root.findall("./terms/dates/*")}


def test_unsigned_addendum_has_document_date_not_signature_date(tmp_path):
    dates = _parsed_dates(tmp_path, [
        "ПРОЕКТ ДОПОЛНИТЕЛЬНОГО СОГЛАШЕНИЯ № 2 от 20.12.2026",
        "К договору поставки № Т-01 от 01.12.2026.",
        "Статус: не подписано ни одной стороной.",
        "Предлагаемый срок оплаты: 45 календарных дней.",
    ])
    assert dates == {"document_date": "20.12.2026"}


def test_explicit_signature_declaration_is_not_verified_signature(tmp_path):
    dates = _parsed_dates(tmp_path, [
        "ДОПОЛНИТЕЛЬНОЕ СОГЛАШЕНИЕ № 1 от 10.12.2026",
        "Статус: подписано обеими сторонами 11.12.2026.",
        "Срок оплаты: 30 календарных дней.",
    ])
    assert dates == {
        "document_date": "10.12.2026",
        "declared_signature_date": "11.12.2026",
    }


def test_due_date_and_future_signing_are_not_signature_evidence(tmp_path):
    dates = _parsed_dates(tmp_path, [
        "ДОГОВОР ПОСТАВКИ № 1",
        "Товар поставляется до 15.12.2026.",
        "Договор должен быть подписан обеими сторонами 20.12.2026.",
    ])
    assert dates == {}


def test_date_parser_uses_new_cache_namespace(tmp_path):
    path = tmp_path / "sample.txt"
    path.write_text("Договор", encoding="utf-8")
    assert DocumentParser()._file_cache_key(str(path)).startswith("xml_cache:v3:")


def test_plain_text_preserves_short_legal_conditions(tmp_path):
    path = tmp_path / 'short_conditions.txt'
    path.write_text('1. Срок оплаты\n30 дней.\n2. Размер штрафа\n100 %\n3. Условие\nНе ранее.\n', encoding='utf-8')
    parser = DocumentParser()
    parser._redis = None
    root = ET.fromstring(parser.parse(str(path)))
    clauses = root.findall('./clauses/clause')
    assert [c.findtext('./content/paragraph') for c in clauses] == ['30 дней.', '100 %', 'Не ранее.']


def test_pdf_preserves_short_legal_conditions(tmp_path):
    from reportlab.pdfgen.canvas import Canvas

    path = tmp_path / 'short_conditions.pdf'
    pdf = Canvas(str(path))
    page = pdf.beginText(40, 750)
    for line in (
        'Supply agreement. The parties confirm the following terms of payment and liability.',
        'This synthetic document contains short terms on separate lines.',
        '1. Payment', '30 days.', '2. Penalty', '100 %', '3. Condition', 'Not before',
    ):
        page.textLine(line)
    pdf.drawText(page)
    pdf.save()
    parser = DocumentParser()
    parser._redis = None
    root = ET.fromstring(parser.parse(str(path)))
    clauses = root.findall('./clauses/clause')
    assert [c.findtext('./content/paragraph') for c in clauses[1:]] == ['30 days.', '100 %', 'Not before']
