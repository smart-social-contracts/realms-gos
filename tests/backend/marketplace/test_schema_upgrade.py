"""An upgrade to this code is accepted wherever a released marketplace runs.

A canister keeps the layout of its records at each upgrade, and refuses the next one when it adds a field without a
default to a record with no ``migrate()``. A canister only installed keeps none, so a fresh install never shows it.
``released_schemas.json`` holds the layouts of v0.7.0, v0.8.3-rc7 and v0.8.3 (production and staging since December 2026).
Add a release's layout when it is deployed.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from ic_python_db import Entity
from ic_python_db.schema import SchemaIncompatibleError, check_upgrade_compatibility

from marketplace_backend.core import models

RELEASED = json.loads(Path(__file__).with_name("released_schemas.json").read_text())


def upgrade(schema, module):
    records = {
        name: value
        for name, value in vars(module).items()
        if isinstance(value, type) and issubclass(value, Entity) and value is not Entity
    }
    db = SimpleNamespace(load=lambda *_: schema, save=lambda *_: None, _entity_types=records)
    return check_upgrade_compatibility(db)


@pytest.mark.parametrize("version", RELEASED)
def test_the_marketplace_accepts_the_upgrade(version):
    upgrade(RELEASED[version], models)


def test_a_new_field_without_a_default_is_refused():
    class Record(Entity):
        added = models.String()

    with pytest.raises(SchemaIncompatibleError, match="Record.added"):
        upgrade({"Record": {"version": 1, "fields": {}, "relationships": {}}}, SimpleNamespace(Record=Record))


def test_the_only_new_fields_a_migrate_answers_for_are_these():
    unsafe = {(c.entity_type, c.field) for c in upgrade(RELEASED["v0.8.3-rc7"], models) if not c.safe}
    added = ("admin_delisted", "shown", "queued")
    assert unsafe == {(table.__name__, field) for table in models.LISTING_TABLES for field in added}
