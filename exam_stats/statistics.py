"""집계/피벗 로직. DB 비의존 — 단위테스트 가능.

세밀 행 (operator_name, device_name, date, cnt) 을 받아
건수(count) 또는 점수(score = cnt × 장비가중치) 로 환산한 뒤 피벗한다.
"""
from dataclasses import dataclass


@dataclass
class PivotTable:
    columns: list
    rows: list          # [{"label":..., "cells": {...}, "total": int}, ...]
    col_totals: dict
    grand_total: int


def _weight(cnt, dev, mode, scores):
    if mode == "score":
        return cnt * int(scores.get(dev, 1))
    return cnt


def device_triples(fine_rows, mode="count", scores=None):
    """검사자 × 장비 삼중항. fine_rows: [(op, dev, date, cnt), ...]"""
    scores = scores or {}
    out = {}
    for op, dev, _d, cnt in fine_rows:
        out[(op, dev)] = out.get((op, dev), 0) + _weight(cnt, dev, mode, scores)
    return [(op, dev, v) for (op, dev), v in out.items()]


def date_triples(fine_rows, mode="count", scores=None):
    """검사자 × 일자 삼중항. 점수 모드면 장비가중치를 반영해 합산."""
    scores = scores or {}
    out = {}
    for op, dev, d, cnt in fine_rows:
        out[(op, d)] = out.get((op, d), 0) + _weight(cnt, dev, mode, scores)
    return [(op, d, v) for (op, d), v in out.items()]


def pivot(triples, sort_columns=None):
    """triples: iterable of (row_key, col_key, value)."""
    col_set = set()
    matrix = {}
    for row_key, col_key, value in triples:
        col_set.add(col_key)
        matrix.setdefault(row_key, {})
        matrix[row_key][col_key] = matrix[row_key].get(col_key, 0) + value

    columns = sorted(col_set) if sort_columns is None else list(sort_columns)
    rows = []
    col_totals = {c: 0 for c in columns}
    grand_total = 0
    for row_key in sorted(matrix.keys()):
        cells = matrix[row_key]
        row_total = 0
        for c in columns:
            v = cells.get(c, 0)
            row_total += v
            col_totals[c] += v
        grand_total += row_total
        rows.append({"label": row_key, "cells": cells, "total": row_total})
    return PivotTable(columns, rows, col_totals, grand_total)
