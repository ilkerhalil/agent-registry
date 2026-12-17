"""Sunucu tarafı kapı, DB kataloğunda yazmayan kapsamı sürümlenmiş dosyadan tamamlar.

İki kaynak var: registry'deki onay kaydı ve Git'teki katalog dosyası. Kayıt
`required_scopes` yazmıyorsa kapı onu "bedava" saymamalı, ama onayı da geçersiz
kılmamalı — dosyadaki ilan devreye girer. İkisi de susarsa kapı fail-closed düşer.
"""

from __future__ import annotations

from agent_registry import store
from agent_registry.service.catalogs import load_catalog_data


def _put_tool(client, name: str, **extra):
    payload = {"owner": "platform", **extra}
    assert client.put(f"/v1/catalogs/tools/{name}", json=payload).status_code == 200


def test_the_versioned_file_fills_a_registry_entry_that_is_silent(client):
    _put_tool(client, "branch_assign")  # required_scopes yok

    tools = {t["name"]: t for t in load_catalog_data("denizbank")["tools"]["tools"]}

    assert tools["branch_assign"]["required_scopes"] == ["branches:write"]


def test_the_registry_entry_wins_when_it_declares_scopes(client):
    """Onay kaydı kendi kararını yazar; dosya yalnız boşluğu doldurur."""
    _put_tool(client, "claim_read", required_scopes=[])

    tools = {t["name"]: t for t in load_catalog_data("denizbank")["tools"]["tools"]}

    assert tools["claim_read"]["required_scopes"] == []


def test_a_tool_declared_nowhere_stays_undeclared(client):
    """Ne kayıt ne dosya konuşuyorsa kapı bunu geçirmemeli; tamamlama uydurmuyor."""
    _put_tool(client, "global_tool")

    tools = {t["name"]: t for t in load_catalog_data("denizbank")["tools"]["tools"]}

    assert tools["global_tool"]["required_scopes"] is None


def test_the_store_is_not_mutated_by_reading_catalogs(client):
    """Tamamlama okuma yolunda; kaydı yazmıyor (onay sessizce değişmemeli)."""
    _put_tool(client, "branch_assign")

    load_catalog_data("denizbank")

    assert store.list_tools("denizbank")[0]["required_scopes"] is None


def test_one_registry_row_does_not_hide_the_versioned_catalogues(client):
    """Bir aracı onaylamak takımları, modelleri ve diğer araçları katalogdan düşürmez.

    Önceden herhangi bir DB satırı varsa dosya bütünüyle yok sayılıyordu: ilk araç
    onayından sonra kapı `team not defined`, `models: missing` diyor ve hiçbir sürüm
    terfi edemiyordu.
    """
    _put_tool(client, "branch_assign")

    catalogs = load_catalog_data("denizbank")
    tools = {t["name"] for t in catalogs["tools"]["tools"]}
    teams = set(catalogs["teams"]["teams"])
    models = {m["name"] for m in catalogs["models"]["models"]}

    assert {"branch_assign", "claim_read", "policy_lookup"} <= tools
    assert "hasar-operasyon" in teams
    assert {"small-classifier", "large-reasoner"} <= models


def test_a_registry_entry_with_the_same_name_still_wins(client):
    _put_tool(client, "claim_read", owner="platform", required_scopes=[])

    entries = load_catalog_data("denizbank")["tools"]["tools"]
    tools = {t["name"]: t for t in entries}
    names = [t["name"] for t in entries]

    assert tools["claim_read"]["owner"] == "platform"
    assert tools["claim_read"]["required_scopes"] == []
    assert len(names) == len(set(names))
