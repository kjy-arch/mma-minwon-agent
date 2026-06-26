"""
엑셀 민원 데이터 로더
"""
import html
import openpyxl
from pathlib import Path
from utils.models import MinwonInput


def load_minwon_data(filepath: str | Path) -> list[MinwonInput]:
    wb = openpyxl.load_workbook(str(filepath))
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))

    results = []
    for row in rows[1:]:  # 헤더 제외
        if not row[0]:
            continue
        results.append(MinwonInput(
            id=str(row[0]),
            title=html.unescape(str(row[1])) if row[1] else "",
            content=html.unescape(str(row[2])) if row[2] else "",
        ))
    return results
