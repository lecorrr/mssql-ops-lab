"""On the day when every server is gone, the names of the files in the store are all there is to start from."""

import datetime as dt
import importlib.util
from types import ModuleType

import pytest

from opslab import catalog


def _program() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sync_backup_catalog", catalog.PROGRAM)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PROGRAM = _program()


def test_a_name_says_everything_about_a_backup() -> None:
    assert PROGRAM.describe("trade/20261224/trade_log_20261224T010203456_sql2.trn", 512) == {
        "key": "trade/20261224/trade_log_20261224T010203456_sql2.trn",
        "size": 512,
        "database": "trade",
        "kind": "log",
        "server": "sql2",
        "started": "2026-12-24T01:02:03.456",
    }


@pytest.mark.parametrize(
    "key",
    [
        "probe/a",
        "trade/20261224/service_log_20261224T010203456_sql2.trn",  # in the folder of another database
        "trade/20261224/trade_diff_20261224T010203456_sql2.bak",  # a kind that nobody here makes
        "trade/20261224/trade_log_20261324T010203456_sql2.trn",  # there is no thirteenth month
        "trade/20261224/trade_log_20261224T010203456_sql2.trn.tmp",
        "old/trade/20261224/trade_log_20261224T010203456_sql2.trn",
    ],
)
def test_what_is_not_a_backup_of_ours_is_left_out(key: str) -> None:
    assert PROGRAM.describe(key, 512) is None


def test_an_empty_file_is_a_backup_that_was_never_finished() -> None:
    assert PROGRAM.describe("trade/20261224/trade_log_20261224T010203456_sql2.trn", 0) is None


@pytest.mark.parametrize(
    ("query", "signature"),
    [
        ("lifecycle=", "fea454ca298b7da1c68078a5d1bdbfbbe0d65c699e0f91ac7a200a0136783543"),
        ("max-keys=2&prefix=J", "34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7"),
    ],
)
def test_the_signature_is_the_one_in_amazons_examples(query: str, signature: str) -> None:
    """The keys and the results are printed in the documentation of S3 (Signature Version 4, Authorization header)."""
    config = {
        "host": "examplebucket.s3.amazonaws.com",
        "access_key": "AKIAIOSFODNN7EXAMPLE",
        "secret_key": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
    }
    headers = PROGRAM.signed_headers(config, "/", query, dt.datetime(2013, 5, 24, tzinfo=dt.UTC))
    assert headers["Authorization"].endswith(f"Signature={signature}")


def test_a_name_with_a_quote_stays_one_text() -> None:
    assert "O''Brien" in PROGRAM.statement([{"key": "O'Brien"}])
