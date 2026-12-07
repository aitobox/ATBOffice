# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""SheetGeometry positions agree with sizes for hidden, resized rows/cols (issue #505)."""

from __future__ import annotations

import random

import pytest

from atboffice.modules.spreadsheet.models.sheet_model import SheetGeometry


def _random_geometry(seed: int) -> SheetGeometry:
    rng = random.Random(seed)
    geo = SheetGeometry(default_row_height=20, default_col_width=64)
    for _ in range(25):
        geo.set_row_height(rng.randrange(60), rng.randrange(0, 80))
        geo.set_col_width(rng.randrange(40), rng.randrange(0, 200))
    geo.hidden_rows.update(rng.sample(range(60), 12))
    geo.hidden_cols.update(rng.sample(range(40), 8))
    return geo


@pytest.mark.parametrize("seed", range(20))
def test_row_and_col_pos_equal_sum_of_sizes(seed: int) -> None:
    geo = _random_geometry(seed)
    for r in range(70):
        assert geo.row_pos(r) == sum(geo.row_size(i) for i in range(r)), r
    for c in range(50):
        assert geo.col_pos(c) == sum(geo.col_size(i) for i in range(c)), c


@pytest.mark.parametrize("seed", range(10))
def test_hit_testing_agrees_with_positions(seed: int) -> None:
    geo = _random_geometry(seed)
    for r in range(60):
        if geo.row_size(r) > 0:
            assert geo.find_row_at(geo.row_pos(r)) == r
            assert geo.find_row_at(geo.row_pos(r) + geo.row_size(r) - 1) == r
    for c in range(40):
        if geo.col_size(c) > 0:
            assert geo.find_col_at(geo.col_pos(c)) == c


def test_hidden_resized_row_contributes_nothing() -> None:
    geo = SheetGeometry(default_row_height=20, default_col_width=64)
    geo.set_row_height(2, 100)
    geo.hidden_rows.add(2)
    geo.set_col_width(1, 300)
    geo.hidden_cols.add(1)
    assert geo.row_pos(5) == 4 * 20
    assert geo.col_pos(3) == 2 * 64
