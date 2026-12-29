from decimal import Decimal

import pandas as pd
import pytest

from procurement.reconcile import KEYS, compare, read_powerbi_export

HEADER = "[slice]\t[member]\t[Spend]\t[Late Lines]\n"


def totals(*rows):
    return pd.DataFrame([(*key, Decimal(value)) for *key, value in rows], columns=[*KEYS, "value"])


EXPECTED = totals(("Spend", "Total", "All", "1011109196.64"), ("Late Lines", "Total", "All", "3"))


def test_pasted_result_matches(tmp_path):
    file = tmp_path / "pasted.txt"
    file.write_text(HEADER + "Total\tAll\t1011109196.64\t3.00\n", encoding="utf-8")
    assert compare(EXPECTED, read_powerbi_export(file)).empty


def test_saved_csv_with_table_names_matches(tmp_path):
    file = tmp_path / "saved.csv"
    file.write_text(
        'T[slice],T[member],T[Spend],T[Late Lines]\nTotal,All,"1,011,109,196.64",3\n',
        encoding="utf-8-sig",
    )
    assert compare(EXPECTED, read_powerbi_export(file)).empty


def test_one_paisa_is_a_difference(tmp_path):
    file = tmp_path / "pasted.txt"
    file.write_text(HEADER + "Total\tAll\t1011109196.65\t3.00\n", encoding="utf-8")
    assert compare(EXPECTED, read_powerbi_export(file))["metric"].tolist() == ["Spend"]


def test_a_missing_total_is_a_difference_unless_it_is_zero():
    actual = totals(("Spend", "Total", "All", "1011109196.64"), ("Spend", "Category", "X", "0"))
    assert compare(EXPECTED, actual)["metric"].tolist() == ["Late Lines"]


def test_wrong_file_is_explained(tmp_path):
    file = tmp_path / "wrong.csv"
    file.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no column named member, slice"):
        read_powerbi_export(file)
