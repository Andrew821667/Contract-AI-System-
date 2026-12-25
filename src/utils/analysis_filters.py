# -*- coding: utf-8 -*-
"""
Analysis Filters — вспомогательные предикаты для фильтрации рисков и полей.

Выделены из contract_analyzer_agent.py для переиспользования и тестируемости.
"""
from datetime import date, datetime
import re
from typing import Any, Dict, Optional


def should_ignore_future_date_risk(text: str, analysis_date_iso: Optional[str]) -> bool:
    """Suppress a future-date false positive only when the cited date is known."""
    if not analysis_date_iso:
        return False
    try:
        as_of = date.fromisoformat(analysis_date_iso[:10])
    except (ValueError, TypeError):
        return False

    text_lower = text.lower()
    if not any(marker in text_lower for marker in ('дата в будущем', 'будущей дат', 'будущая дат', 'future date')):
        # Actual expiry can be a material risk; never discard it on a keyword alone.
        return False

    months = dict(zip(
        'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split(),
        range(1, 13),
    ))
    dates = set()
    for value in re.findall(r'(?<!\d)\d{4}-\d{2}-\d{2}|(?<!\d)\d{2}\.\d{2}\.\d{4}', text_lower):
        try:
            dates.add(datetime.strptime(value, '%d.%m.%Y' if '.' in value else '%Y-%m-%d').date())
        except ValueError:
            continue
    for day, month, year in re.findall(r'\b(\d{1,2})\s+(' + '|'.join(months) + r')\s+(\d{4})\b', text_lower):
        try:
            dates.add(date(int(year), months[month], int(day)))
        except ValueError:
            continue
    # The analysis date is often repeated in the generated explanation.
    candidates = dates - {as_of}
    return len(candidates) == 1 and next(iter(candidates)) < as_of


def should_ignore_required_field(item: Dict[str, Any]) -> bool:
    """
    Возвращает True, если незаполненное поле является техническим артефактом
    и не должно показываться пользователю.

    Технические артефакты: UUID-поля, метаданные парсера, служебные атрибуты XML.
    """
    technical_markers = [
        'uuid', 'parsed_at', 'metadata', 'file_name', 'docx',
        'автор', 'author', 'title', 'без названия',
    ]
    combined = ' '.join([
        str(item.get('title', '')),
        str(item.get('snippet', '')),
        str(item.get('section_name', '')),
        str(item.get('xpath_location', '')),
    ]).lower()

    if any(marker in combined for marker in technical_markers):
        return True
    snippet = str(item.get('snippet', '')).lower()
    section = ' '.join((str(item.get('title', '')), str(item.get('section_name', '')))).lower()
    return (
        'подпис' in section
        and bool(re.search(r'(?:директор|руководител[ья]|подпись)\s*_{2,}', snippet))
    )


def should_ignore_signatory_authority_risk(text: str) -> bool:
    """
    Возвращает True, если риск касается полномочий подписанта при наличии
    стандартной формулировки о действии по уставу/доверенности.

    LLM иногда помечает как риск отсутствие явного указания полномочий,
    даже когда в договоре есть стандартная фраза «действует на основании Устава».
    """
    text_lower = text.lower()

    # Признаки, что риск о полномочиях подписанта
    authority_markers = [
        'полномочи', 'доверенност', 'устав', 'учредительн',
        'signatory', 'authority', 'authorized',
        'действует на основании', 'уполномочен',
    ]
    is_authority_risk = any(marker in text_lower for marker in authority_markers)
    if not is_authority_risk:
        return False

    # Если в тексте уже есть ссылка на документ-основание — игнорируем
    basis_markers = [
        'на основании устава', 'на основании доверенности',
        'действует на основании', 'уполномочен на основании',
        'based on charter', 'power of attorney',
    ]
    has_basis = any(marker in text_lower for marker in basis_markers)
    return has_basis
