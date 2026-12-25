"""Check real parser → risk coverage → evidence, including tables and long clauses."""
import re

from docx import Document

from src.services.analysis_evidence import capture_snapshot
from src.services.clause_extractor import ClauseExtractor
from src.services.document_parser import DocumentParser
from src.services.risk_analyzer import RiskAnalyzer


class LocalModelStub:
    provider = 'ollama'

    def __init__(self):
        self.prompts = []

    def call(self, **kwargs):
        prompt = kwargs['prompt']
        self.prompts.append(prompt)
        return {'analyses': [
            {'clause_number': int(num), 'risks': [], 'required_fields': [], 'overall_risk_level': 'info'}
            for num in re.findall(r'^ПУНКТ (\d+) \[', prompt, flags=re.M)
        ]}


def test_coverage_counts_original_sections_and_table_rows_after_fragment_merging(tmp_path):
    doc = Document()
    doc.add_heading('Договор поставки', 0)
    for i in range(1, 56):
        doc.add_heading(f'{i}. Условие договора', level=1)
        text = f'Покупатель обязуется выполнить обязательство номер {i}.'
        if i == 1:
            text += ' Дополнительные документы передаются по мере готовности.' * 125
            text += ' Последнее условие: оплата удерживается бессрочно.'
        doc.add_paragraph(text)
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = 'Товар'
    table.cell(0, 1).text = 'Оплата'
    table.cell(1, 0).text = 'Вымышленный товар'
    table.cell(1, 1).text = 'Отсрочка 180 дней'
    path = tmp_path / 'lifecycle.docx'
    doc.save(path)

    xml = DocumentParser().parse(str(path))
    clauses = ClauseExtractor.extract_clauses(xml)
    model = LocalModelStub()
    analyses = RiskAnalyzer(model).analyze_clauses_batch(clauses, parallel=False)
    report = capture_snapshot(xml, clauses, analyses, None, [])['coverage']

    assert report['source_units'] >= 57
    assert report['status'] == 'complete'
    assert report['checked'] == report['source_units'] == len(clauses) == len(analyses)
    assert any(a.get('fragment_count', 1) > 1 for a in analyses)
    assert any('оплата удерживается бессрочно' in p for p in model.prompts)
    assert any('Отсрочка 180 дней' in p for p in model.prompts)
    assert any(u['xpath'] == '/tables/table[1]/row[2]' and u['status'] == 'checked' for u in report['units'])


def test_short_and_heading_only_conditions_are_checked():
    xml = ('<contract><clauses>'
           '<clause id="one"><title>1. Срок оплаты</title><content><paragraph>30 дней.</paragraph></content></clause>'
           '<clause id="two"><title>2. Штраф 100%</title><content/></clause>'
           '</clauses></contract>')
    clauses = ClauseExtractor.extract_clauses(xml)
    model = LocalModelStub()
    analyses = RiskAnalyzer(model).analyze_clauses_batch(clauses, parallel=False)
    report = capture_snapshot(xml, clauses, analyses, None, [])['coverage']
    assert [c['text'] for c in clauses] == ['30 дней.', '2. Штраф 100%']
    assert report['checked'] == 2 and report['status'] == 'complete'
