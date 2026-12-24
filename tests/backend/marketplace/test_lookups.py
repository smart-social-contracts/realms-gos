"""A lookup by id names the row whose id it is, never the row whose number it is.

``Entity[key]`` in ic-python-db tries the internal row number first and the alias second, so an id made of digits
(an extension "1", a principal "1") would name whatever row has that number. Every lookup by id in the marketplace goes
through core.models.by_alias, which reads the alias alone."""

from marketplace_backend.api import extensions as ext_api
from marketplace_backend.api import licenses as lic_api
from marketplace_backend.core.models import ExtensionListingEntity, by_alias

from .test_extensions import _create as create_extension


def test_an_id_made_of_digits_names_no_other_listing(as_caller):
    as_caller("dev-1")
    assert create_extension()["success"]  # "voting", the first row
    assert ext_api.get_extension_details("1")["success"] is False
    assert create_extension(extension_id="1", file_registry_namespace="ext/1/0.1.0")["success"]
    assert ext_api.get_extension_details("1")["extension"]["extension_id"] == "1"
    assert ExtensionListingEntity["voting"].name == "Voting"  # untouched


def test_a_principal_made_of_digits_reads_no_other_licence(as_caller):
    as_caller("dev-1")
    assert create_extension()["success"]  # grants dev-1 a licence: the first licence row
    assert lic_api.check_license("dev-1")["success"] is True
    assert lic_api.check_license("1")["success"] is False


def test_by_alias_reads_the_alias_and_nothing_else(as_caller):
    as_caller("dev-1")
    assert create_extension()["success"]
    assert by_alias(ExtensionListingEntity, "voting").extension_id == "voting"
    assert by_alias(ExtensionListingEntity, "1") is None
    assert by_alias(ExtensionListingEntity, None) is None
