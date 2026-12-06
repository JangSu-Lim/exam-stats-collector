"""피벗 결과를 엑셀(.xlsx)로 내보내기. 현재 보기(건수/점수) 기준으로 두 시트를 만든다."""
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

from .statistics import date_triples, device_triples, pivot

_ACCENT = "7FB2DB"
_HEADER_FILL = PatternFill("solid", fgColor=_ACCENT)
_HEADER_FONT = Font(color="0B2E4A", bold=True)
_TOTAL_FONT = Font(bold=True)
_CENTER = Alignment(horizontal="center")


def _write_sheet(ws, pv, row_header):
    headers = [row_header, "합계"] + list(pv.columns)   # 검사자 / 합계 / 장비(또는 일자)
    ws.append(headers)
    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = _CENTER
    for row in pv.rows:
        ws.append([row["label"], row["total"]] + [row["cells"].get(c, 0) for c in pv.columns])
    total_line = ["합계", pv.grand_total] + [pv.col_totals.get(c, 0) for c in pv.columns]
    ws.append(total_line)
    for c in range(1, len(total_line) + 1):
        ws.cell(row=ws.max_row, column=c).font = _TOTAL_FONT
    ws.column_dimensions["A"].width = 16
    for i in range(2, len(headers) + 1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = 12


def export(path, fine_rows, mode="count", scores=None, period_label=""):
    """fine_rows: [(op, dev, date, cnt)]. mode: 'count' | 'score'."""
    scores = scores or {}
    dev_pv = pivot(device_triples(fine_rows, mode, scores))
    date_pv = pivot(date_triples(fine_rows, mode, scores))

    wb = Workbook()
    ws1 = wb.active
    ws1.title = "검사자x장비"
    _write_sheet(ws1, dev_pv, "검사자")
    ws2 = wb.create_sheet("검사자x일자")
    _write_sheet(ws2, date_pv, "검사자")

    label = ("점수" if mode == "score" else "건수")
    for ws in (ws1, ws2):
        ws.insert_rows(1)
        head = f"[{label}] 기간: {period_label}" if period_label else f"[{label}]"
        ws.cell(row=1, column=1, value=head).font = _TOTAL_FONT

    wb.save(path)
    return path
