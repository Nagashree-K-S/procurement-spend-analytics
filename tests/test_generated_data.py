"""Check cleaning against the answer key that the generator writes."""

import hashlib

import pandas as pd
import pytest

from procurement.clean import clean_all
from procurement.config import DEFAULT_SEED
from procurement.generate import KEPT, generate

ROW = ["source_file", "source_row"]


@pytest.fixture(scope="module")
def cleaned(generated):
    return clean_all(generated[0])


@pytest.fixture(scope="module")
def answer_key(generated):
    return pd.read_csv(generated[1] / "injected_errors.csv")


@pytest.fixture(scope="module")
def rejected(cleaned):
    return pd.concat([t.rejected for t in cleaned.values()])


def test_every_row_is_accepted_or_rejected_once(cleaned):
    for table in cleaned.values():
        rows = [*table.accepted["source_row"], *table.rejected["source_row"]]
        assert sorted(rows) == list(range(1, table.rows_read + 1)), table.name


def test_every_rejected_row_has_a_reason(rejected):
    assert rejected["reason_code"].str.len().gt(0).all()
    assert rejected["reason_detail"].str.len().gt(0).all()


def test_every_injected_error_is_caught(answer_key, rejected):
    wrong = answer_key[answer_key["expected"] != KEPT]
    found = wrong.merge(rejected, on=ROW, how="left")
    # A row can have its own error and also a rejected parent. Either reason is right.
    right = (found["reason_code"] == found["expected"]) | (
        found["reason_code"] == "PARENT_REJECTED"
    )
    assert len(wrong) > 1000
    assert found[~right].empty


def test_no_good_row_is_rejected(answer_key, rejected):
    """Rows without an injected error may only fall with their parent."""
    others = rejected.merge(answer_key, on=ROW, how="left", indicator=True)
    others = others[others["_merge"] == "left_only"]
    assert set(others["reason_code"]) == {"PARENT_REJECTED"}


def test_rows_with_a_harmless_gap_are_kept(answer_key, cleaned):
    kept = answer_key[answer_key["expected"] == KEPT]
    flagged = pd.concat([t.warnings for t in cleaned.values()])
    accepted = pd.concat(
        [t.accepted[["source_row"]].assign(source_file=f"{t.name}.csv") for t in cleaned.values()]
    )
    assert len(kept.merge(accepted, on=ROW)) == len(kept)
    assert len(kept.merge(flagged, on=ROW)) == len(kept)


def test_same_seed_gives_the_same_files(generated, tmp_path):
    generate(DEFAULT_SEED, tmp_path / "raw", tmp_path / "truth")

    def digest(folder):
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.glob("*.csv")}

    assert digest(tmp_path / "raw") == digest(generated[0])
