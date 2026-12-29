from __future__ import annotations

import csv
import os
from dataclasses import replace
from pathlib import Path

import psycopg
import pytest

from procurement.clean import clean_all
from procurement.config import DEFAULT_SEED, DatabaseSettings
from procurement.generate import generate
from procurement.load import load

HEADERS = {
    "departments": "department_code,department_name,site",
    "vendors": "vendor_code,vendor_name,city,category,payment_terms_days,is_msme,onboarded_date",
    "items": "item_code,item_name,category,unit,standard_price",
    "purchase_requests": "request_number,request_date,department_code,requested_by,item_code,"
    "quantity,needed_by_date,status",
    "tenders": "tender_number,category,department_code,request_date,published_date,closing_date,"
    "award_date,awarded_vendor_code,estimated_value,status",
    "tender_bids": "bid_number,tender_number,vendor_code,bid_date,bid_amount,is_compliant",
    "purchase_orders": "po_number,po_date,vendor_code,department_code,tender_number,status",
    "purchase_order_lines": "po_number,line_number,request_number,item_code,quantity,unit_price,"
    "promised_date",
    "deliveries": "receipt_number,po_number,line_number,receipt_date,quantity_received,"
    "quantity_rejected",
    "invoices": "invoice_number,vendor_code,po_number,line_number,invoice_date,quantity_billed,"
    "unit_price_billed,amount,gst_amount",
}

MASTERS = {
    "departments": ["D1,Production,Hosur"],
    "vendors": [
        "V1,Alpha,Pune,Electrical,30,Y,2020-01-01",
        "V2,Beta,Pune,Electrical,30,N,2020-01-01",
    ],
    "items": ["I1,Cable,Electrical,MTR,100.00", "I2,Switch,Electrical,NOS,50.00"],
}


def write_sources(folder: Path, **files: list[str]) -> Path:
    """Write a full set of source files. Files that are not named get only a header."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, header in HEADERS.items():
        with (folder / f"{name}.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(header.split(","))
            for line in files.get(name, MASTERS.get(name, [])):
                writer.writerow(line.split(","))
    return folder


@pytest.fixture(scope="session")
def generated(tmp_path_factory) -> tuple[Path, Path]:
    """The real generated files, in a temporary folder."""
    folder = tmp_path_factory.mktemp("generated")
    generate(DEFAULT_SEED, folder / "raw", folder / "truth")
    return folder / "raw", folder / "truth"


@pytest.fixture(scope="session")
def test_database() -> DatabaseSettings:
    """A separate database, so that tests never touch the loaded project data."""
    try:
        settings = DatabaseSettings.load()
        with psycopg.connect(**settings.connect_args(), connect_timeout=5, autocommit=True) as conn:
            name = f"{settings.name}_test"
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", [name]).fetchone():
                conn.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(
                    psycopg.sql.Identifier(name)))  # fmt: skip
    except (SystemExit, psycopg.OperationalError) as error:
        if os.environ.get("CI"):
            raise
        pytest.skip(f"no database: {error}")
    return replace(settings, name=name)


@pytest.fixture
def load_sources(test_database, tmp_path):
    """Load hand-written source rows and return an open connection."""
    connections = []

    def run(**files: list[str]) -> psycopg.Connection:
        conn = psycopg.connect(**test_database.connect_args())
        connections.append(conn)
        load(conn, clean_all(write_sources(tmp_path / "raw", **files)))
        return conn

    yield run
    for conn in connections:
        conn.close()
