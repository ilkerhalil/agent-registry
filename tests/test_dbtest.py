"""Test veritabanı seçiminin sözleşmesi: paket paylaşılan veritabanına dokunamaz."""

import os

import pytest

from tests.dbtest import assert_test_database, test_database_url


def test_derives_a_test_suffixed_database():
    url = test_database_url("postgresql://u:p@example.test:5432/agentregistry", create=False)
    assert url == "postgresql://u:p@example.test:5432/agentregistry_test"


def test_keeps_a_name_that_already_ends_in_test():
    url = test_database_url("postgresql://u:p@example.test:5432/agentregistry_test", create=False)
    assert url == "postgresql://u:p@example.test:5432/agentregistry_test"


def test_refuses_a_shared_database():
    with pytest.raises(RuntimeError, match="TRUNCATE"):
        assert_test_database("postgresql://u:p@host:5432/agentregistry")


def test_refuses_an_unsafe_name():
    with pytest.raises(RuntimeError, match="güvenli olmayan"):
        assert_test_database("postgresql://u:p@host:5432/agentregistry-test_test")


def test_explicit_url_is_used_verbatim(monkeypatch):
    monkeypatch.setenv(
        "REGISTRY_TEST_DATABASE_URL", "postgresql://u:p@example.test:5432/custom_test"
    )
    assert test_database_url(create=False) == "postgresql://u:p@example.test:5432/custom_test"


def test_explicit_shared_url_is_rejected(monkeypatch):
    """Açıkça verilen URL de `_test` ile bitmek zorunda."""
    monkeypatch.setenv("REGISTRY_TEST_DATABASE_URL", "postgresql://u:p@host:5432/agentregistry")
    with pytest.raises(RuntimeError, match="TRUNCATE"):
        test_database_url(create=False)


def test_the_running_suite_is_not_on_a_shared_database():
    """Bu testin koştuğu veritabanı `_test` ile bitmek zorunda."""
    assert os.environ["DATABASE_URL"].endswith("_test")
