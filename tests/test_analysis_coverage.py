import pytest

from src.services.clause_extractor import ClauseExtractor
from src.services.risk_analyzer import RiskAnalyzer


def _clause(num, text='Условие договора'):
    return {'number': num, 'id': f'clause-{num}', 'xpath': f'/clauses/clause[{num}]',
            'title': f'{num}. Условие', 'text': text, 'type': 'general'}


class FakeLLM:
    provider = 'ollama'

    def __init__(self, response):
        self.response = response
        self.prompts = []

    def call(self, **kwargs):
        self.prompts.append(kwargs['prompt'])
        return {'analyses': self.response}


def test_extractor_retains_late_sections_and_long_text():
    tail = 'Критическое условие: покупатель вправе удержать оплату.'
    text = 'А' * 2200 + tail
    xml = '<contract><clauses>' + ''.join(
        f'<clause id="id{i}"><title>{i}. Условие</title><content>'
        f'<paragraph>{text if i == 1 else f"Условие договора номер {i}"}</paragraph>'
        '</content></clause>' for i in range(1, 56)
    ) + '</clauses></contract>'
    clauses = ClauseExtractor.extract_clauses(xml)
    assert len(clauses) == 55
    assert clauses[0]['text'].endswith(tail)
    assert clauses[-1]['number'] == 55
    assert len(ClauseExtractor.extract_clauses(xml, max_clauses=53)) == 53


def test_batch_sends_full_text_and_restores_source_order():
    tail = 'Освобождение покупателя от оплаты.'
    clauses = [_clause(9, 'А' * 2300 + tail), _clause(14)]
    llm = FakeLLM([{'clause_number': 2, 'risks': []},
                   {'clause_number': '1', 'risks': [{'title': 'Риск оплаты'}],
                    'clause_xpath': '/invented'}])
    out = RiskAnalyzer(llm).analyze_clauses_batch(clauses, parallel=False)
    assert tail in llm.prompts[0]
    assert [a['clause_number'] for a in out] == [9, 14]
    assert out[0]['risks'][0]['title'] == 'Риск оплаты'
    assert out[0]['clause_xpath'] == clauses[0]['xpath']
    assert out[0]['clause_id'] == clauses[0]['id']
    assert out[1]['clause_id'] == clauses[1]['id']


@pytest.mark.parametrize('bad', [[], [{'clause_number': 1, 'risks': []}, {'clause_number': 1, 'risks': []}],
                                  [{'clause_number': 1, 'risks': 'invalid'}]])
def test_missing_or_ambiguous_analysis_is_not_success(bad):
    llm = FakeLLM(bad + [{'clause_number': 2, 'risks': []}])
    with pytest.raises(RuntimeError, match='не завершила анализ'):
        RiskAnalyzer(llm).analyze_clauses_batch([_clause(1), _clause(2)], parallel=False)


def test_local_long_batch_splits_by_actual_length():
    llm = FakeLLM([{'clause_number': 1, 'risks': []}])
    out = RiskAnalyzer(llm).analyze_clauses_batch(
        [_clause(1, 'А' * 3500), _clause(2, 'Б' * 3500)], parallel=False
    )
    assert len(llm.prompts) == 2
    assert [a['clause_number'] for a in out] == [1, 2]


def test_oversized_clause_is_split_without_losing_tail():
    text = 'А' * 6500 + 'Критический хвост договора.'
    llm = FakeLLM([{'clause_number': 1, 'risks': [{'title': 'Риск'}], 'overall_risk_level': 'high'}])
    out = RiskAnalyzer(llm).analyze_clauses_batch([_clause(7, text)], parallel=False)
    assert len(llm.prompts) == 2
    assert 'Критический хвост договора.' in llm.prompts[-1]
    assert len(out) == 1 and out[0]['clause_number'] == 7
    assert out[0]['clause_xpath'] == '/clauses/clause[7]'
    assert out[0]['fragment_count'] == 2
    assert len(out[0]['risks']) == 1


def test_missing_fragment_fails_entire_clause():
    class PartialLLM(FakeLLM):
        def call(self, **kwargs):
            result = super().call(**kwargs)
            return result if len(self.prompts) == 1 else {'analyses': []}

    llm = PartialLLM([{'clause_number': 1, 'risks': []}])
    with pytest.raises(RuntimeError, match='не завершила анализ'):
        RiskAnalyzer(llm).analyze_clauses_batch([_clause(7, 'А' * 7500)], parallel=False)


def test_specification_table_is_included_in_clause_analysis(tmp_path):
    from docx import Document
    from src.services.document_parser import DocumentParser

    doc = Document()
    doc.add_heading('Приложение. Спецификация', level=1)
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = 'Товар'
    table.cell(0, 1).text = 'Оплата'
    table.cell(1, 0).text = 'Тестовый товар'
    table.cell(1, 1).text = 'Отсрочка 180 дней'
    path = tmp_path / 'table.docx'
    doc.save(path)
    clauses = ClauseExtractor.extract_clauses(DocumentParser().parse(str(path)))
    row = next(c for c in clauses if c['xpath'] == '/tables/table[1]/row[2]')
    assert 'Оплата' in row['text'] and 'Отсрочка 180 дней' in row['text']
    assert len({c['number'] for c in clauses}) == len(clauses)


def test_failed_cloud_call_is_not_success():
    llm = FakeLLM([])
    llm.provider = 'deepseek'
    with pytest.raises(RuntimeError, match='LLM не вернула'):
        RiskAnalyzer(llm).analyze_clauses_batch([_clause(1)], parallel=False)


def test_contract_agent_does_not_hide_incomplete_cloud_analysis(monkeypatch):
    from types import SimpleNamespace
    from config.settings import settings
    from src.agents.contract_analyzer_agent import ContractAnalyzerAgent

    monkeypatch.setattr(settings, 'full_text_analysis', False)
    agent = ContractAnalyzerAgent.__new__(ContractAnalyzerAgent)
    llm = FakeLLM([])
    llm.provider = 'deepseek'
    agent.risk_analyzer = RiskAnalyzer(llm)
    agent.clause_extractor = SimpleNamespace(extract_clauses=lambda _: [_clause(1)])
    agent._identify_risks_legacy = lambda *a, **k: pytest.fail('must not hide incomplete analysis')
    with pytest.raises(RuntimeError, match='LLM не вернула'):
        agent._identify_risks('<contract/>', {}, {}, None)
