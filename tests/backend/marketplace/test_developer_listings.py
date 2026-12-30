"""What a developer holds is bounded and read from an index: each developer holds at most LISTINGS_MAX listings of each
kind (a controller, who publishes the first-party packages, as many as it lists), and a developer's listings are read
from the index of their developer, not by reading every listing. Until the reindex an upgrade starts has indexed a
table, its listings are read as before."""
import pytest

from marketplace_backend.api import assistants as asst_api
from marketplace_backend.api import codices as codex_api
from marketplace_backend.api import developers as dev_api
from marketplace_backend.api import extensions as ext_api
from marketplace_backend.core import models
from marketplace_backend.core.models import ExtensionListingEntity

from .conftest import settle
from .test_assistants import _create as create_assistant
from .test_codices import _create as create_codex
from .test_extensions import _create as create_extension


@pytest.mark.parametrize("module,create,key", [(ext_api, create_extension, "extension_id"),
                                               (codex_api, create_codex, "codex_id"),
                                               (asst_api, create_assistant, "assistant_id")])
def test_a_developer_holds_at_most_LISTINGS_MAX_listings_of_a_kind(as_caller, monkeypatch, module, create, key):
    monkeypatch.setattr(module, "LISTINGS_MAX", 2)
    as_caller("dev-1")
    ids = [f"one{i}" if key == "extension_id" else f"one{i}/x" for i in range(3)]
    assert create(developer="dev-1", **{key: ids[0]})["success"] and create(developer="dev-1", **{key: ids[1]})["success"]
    refused = create(developer="dev-1", **{key: ids[2]})
    assert refused["success"] is False and "holds at most 2" in refused["error"]
    assert create(developer="dev-1", **{key: ids[0]}, description="an update")["success"]
    as_caller("dev-2")
    assert create(developer="dev-2", **{key: ids[2]})["success"]


def test_a_controller_lists_as_many_as_it_publishes(as_caller, monkeypatch):
    monkeypatch.setattr(ext_api, "LISTINGS_MAX", 1)
    as_caller("controller", controller=True)
    assert all(create_extension(developer="controller", extension_id=f"first{i}")["success"] for i in range(3))


def test_a_developers_listings_are_read_from_the_index_of_their_developer(as_caller, monkeypatch):
    as_caller("dev-1")
    assert create_extension(developer="dev-1", extension_id="mine")["success"]
    as_caller("dev-2")
    assert create_extension(developer="dev-2", extension_id="theirs")["success"]
    monkeypatch.setattr(ExtensionListingEntity, "instances", classmethod(lambda cls: pytest.fail("every row read")))
    assert [e["extension_id"] for e in ext_api.get_developer_extensions("dev-1")] == ["mine"]
    as_caller("controller", controller=True)
    settle(dev_api.transfer_listing("controller", "ext", "mine", "dev-2"))
    assert ext_api.get_developer_extensions("dev-1") == []
    assert sorted(e["extension_id"] for e in ext_api.get_developer_extensions("dev-2")) == ["mine", "theirs"]


def test_until_the_reindex_indexed_a_table_its_listings_are_read_as_before(as_caller, monkeypatch):
    as_caller("dev-1")
    assert create_extension(developer="dev-1", extension_id="mine")["success"]
    phase = len(models.LISTING_TABLES) + models.PRINCIPAL_INDEXES.index((ExtensionListingEntity, "developer"))
    monkeypatch.setattr(models, "_reindex_state", lambda: {"phase": phase})
    assert [e["extension_id"] for e in ext_api.get_developer_extensions("dev-1")] == ["mine"]
