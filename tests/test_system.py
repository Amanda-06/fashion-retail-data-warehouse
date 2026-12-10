"""Menjalankan kasus uji sistem lewat pytest:  pytest tests/test_system.py -v
Kasus yang prasyaratnya tidak ada ditandai skipped; kasus berat (uji pemulihan, bangun ulang skema) hanya jalan bila SYSTEST_FULL=1."""
import os

import pytest

from src import system_test as st

IDS = [c[0] for c in st.CASES]


@pytest.fixture(scope="session", autouse=True)
def _cleanup():
    yield
    st.cleanup()


@pytest.mark.parametrize("cid", IDS)
def test_case(cid):
    _, _, desc, _, fn, heavy = next(c for c in st.CASES if c[0] == cid)
    if heavy and os.getenv("SYSTEST_FULL") != "1":
        pytest.skip("kasus berat; set SYSTEST_FULL=1")
    res, aktual = fn()
    if res is None:
        pytest.skip(aktual)
    assert res, f"{desc}: {aktual}"
