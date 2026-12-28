import json
from unittest.mock import patch, MagicMock

import pytest
import typer

from realms.cli.commands.export_data import export_data_command
from realms.cli.commands.db import (
    CursorDatabaseExplorer,
    NavigationState,
    db_get_command,
    db_schema_command,
    check_dfx_available,
    require_dfx,
)


def _candid(reply):
    """A text reply as dfx prints it."""
    return "(" + json.dumps(json.dumps(reply)) + ")"


def _realm(rows_by_entity, export_error=None, most=None):
    """A ``subprocess.run`` stand-in for ``dfx canister call``: ``status`` and paged ``realm_export``, which returns at
    most ``most`` rows a page, as the realm does for an entity with large rows."""
    calls = []

    def run(cmd, **kwargs):
        name, args = json.loads("[" + cmd[-1][1:-1] + "]")
        args = json.loads(args)
        calls.append((cmd[-2], name, args))
        if name == "status":
            reply = {"ok": True, "version": "test"}
        elif export_error:
            reply = {"ok": False, "error": export_error}
        else:
            rows, start, count = rows_by_entity.get(args["entity"], []), args["from"], args["count"]
            count = min(count, most or count)
            more = start - 1 + count < len(rows)
            reply = {"ok": True, "entity": args["entity"], "rows": rows[start - 1:start - 1 + count],
                     "next": start + count if more else None}
        return MagicMock(returncode=0, stdout=_candid(reply), stderr="")

    run.calls = calls
    return run


def _realm_with_gaps(ids):
    """A ``subprocess.run`` stand-in for a realm whose ``User`` rows have the ids ``ids``: the others were deleted.
    ``from`` is a row id, a page the next ``count`` rows from it, and ``next`` the id after the page's last row (None
    when nothing follows), as ``core.db.page`` answers."""
    calls = []

    def run(cmd, **kwargs):
        name, args = json.loads("[" + cmd[-1][1:-1] + "]")
        args = json.loads(args)
        calls.append(args)
        rows = [{"id": str(i)} for i in ids if args["entity"] == "User" and i >= args["from"]][:args["count"]]
        full = len(rows) == args["count"]
        reply = {"ok": True, "entity": args["entity"], "rows": rows,
                 "next": int(rows[-1]["id"]) + 1 if full and int(rows[-1]["id"]) < max(ids) else None}
        return MagicMock(returncode=0, stdout=_candid(reply), stderr="")

    run.calls = calls
    return run


class TestCursorDatabaseExplorer:
    @pytest.mark.parametrize("entity,row", [
        ("User", {"id": "user1", "nickname": "Test User"}),
        ("Organization", {"id": "org1", "description": "Test Org"}),
        ("Mandate", {"id": "mandate1", "title": "Test Mandate"}),
    ])
    def test_list_entities_reads_one_realm_export_page(self, entity, row):
        explorer = CursorDatabaseExplorer("local", "realm_backend")
        realm = _realm({entity: [row]})

        with patch("subprocess.run", side_effect=realm):
            result = explorer.list_entities(entity, 1, 10)

        assert result["items"] == [{"_type": entity, "_id": row["id"], **row}]
        assert result["next"] is None
        assert realm.calls == [("read", "realm_export", {"entity": entity, "from": 1, "count": 10})]

    def test_a_page_the_realm_cuts_short_is_filled_by_following_next(self):
        rows = [{"sha256": f"sha256:{n}"} for n in range(5)]
        explorer = CursorDatabaseExplorer("local", "realm_backend")
        realm = _realm({"ChapterSource": rows}, most=1)

        with patch("subprocess.run", side_effect=realm):
            result = explorer.list_entities("ChapterSource", 3, 2)

        assert [item["sha256"] for item in result["items"]] == ["sha256:2", "sha256:3"]
        assert result["next"] == 5
        assert [args["from"] for _, _, args in realm.calls if args.get("entity")] == [3, 4]

    def test_a_next_that_does_not_go_forward_is_an_error_and_not_a_loop(self):
        def stuck(cmd, **kwargs):
            name, args = json.loads("[" + cmd[-1][1:-1] + "]")
            args = json.loads(args)
            reply = {"ok": True, "rows": [{"id": "a"}], "next": args["from"]} if name == "realm_export" \
                else {"ok": True}
            return MagicMock(returncode=0, stdout=_candid(reply), stderr="")

        explorer = CursorDatabaseExplorer("local", "realm_backend")

        with patch("subprocess.run", side_effect=stuck) as run:
            result = explorer.list_entities("User", 1, 5)

        assert result == {"error": "User: the realm answered next=1 to from=1", "items": []}
        assert run.call_count == 1

    @pytest.mark.parametrize("deleted", [(), (1,), (2,), (100,), (101,), (150, 151), (250,)])
    def test_a_deleted_id_across_a_page_boundary_repeats_and_skips_no_row(self, deleted):
        ids = [n for n in range(1, 251) if n not in deleted]
        explorer = CursorDatabaseExplorer("local", "realm_backend")

        with patch("subprocess.run", side_effect=_realm_with_gaps(ids)):
            seen = [item["_id"] for item in explorer.all_entities("User")]

        assert seen == [str(n) for n in ids]

    def test_the_export_command_writes_every_row_once_when_an_id_was_deleted(self, tmp_path):
        ids = [n for n in range(1, 251) if n != 2]  # a computed second page would start at 101, a row already read
        realm = _realm_with_gaps(ids)

        with patch("subprocess.run", side_effect=realm), \
             patch("realms.cli.commands.export_data.get_project_root", return_value=tmp_path):
            export_data_command(output_dir=str(tmp_path / "out"), entity_types="User", include_codexes=False)

        exported = json.loads((tmp_path / "out" / "realm_data.json").read_text())
        assert [row["id"] for row in exported] == [str(n) for n in ids]
        assert [call["from"] for call in realm.calls] == [1, 102, 202]  # each page starts at the last row's id + 1

    def test_the_pages_of_the_explorer_start_where_the_realm_said(self):
        ids = [n for n in range(1, 26) if n != 2]
        explorer = CursorDatabaseExplorer("local", "realm_backend")

        with patch("subprocess.run", side_effect=_realm_with_gaps(ids)):
            first = explorer.list_entities("User", 1, 10)
            second = explorer.list_entities("User", first["next"], 10)
            third = explorer.list_entities("User", second["next"], 10)

        assert [i["_id"] for i in first["items"]] == ["1"] + [str(n) for n in range(3, 12)] and first["next"] == 12
        assert [i["_id"] for i in second["items"]] == [str(n) for n in range(12, 22)] and second["next"] == 22
        assert [i["_id"] for i in third["items"]] == [str(n) for n in range(22, 26)] and third["next"] is None

    def test_page_up_and_down_go_back_to_the_start_of_each_page_seen(self):
        ids = [n for n in range(1, 26) if n != 2]
        explorer = CursorDatabaseExplorer("local", "realm_backend")
        explorer.state.view_mode, explorer.state.entity_type = "record_list", type("User", (), {})
        keys = {getattr(b.keys[0], "value", b.keys[0]): b.handler for b in explorer.create_key_bindings().bindings}

        def press(key):
            keys[key](MagicMock())
            return [item["_id"] for item in explorer.state.current_items]

        with patch("subprocess.run", side_effect=_realm_with_gaps(ids)):
            explorer.refresh_data()
            second = press("pagedown")
            third = press("pagedown")
            assert press("pagedown") == third  # nothing follows the third page
            assert press("pageup") == second
            first = press("pageup")
            assert press("pageup") == first  # nor does anything precede the first

        assert first == ["1"] + [str(n) for n in range(3, 12)]
        assert second == [str(n) for n in range(12, 22)]
        assert third == [str(n) for n in range(22, 26)]
        assert explorer.state.page_starts == [1] and (explorer.state.page_num, explorer.state.next_start) == (0, 12)
        assert explorer.state.total_pages == 2

    def test_every_row_of_an_entity_whose_pages_are_cut_short_is_read_once(self):
        rows = [{"sha256": f"sha256:{n}"} for n in range(7)]
        explorer = CursorDatabaseExplorer("local", "realm_backend")

        with patch("subprocess.run", side_effect=_realm({"ChapterSource": rows}, most=2)):
            items = list(explorer.all_entities("ChapterSource", page_size=3))

        assert [item["sha256"] for item in items] == [row["sha256"] for row in rows]

    def test_navigation_state_initialization(self):
        """Test NavigationState initialization."""
        state = NavigationState()
        assert state.entity_type == ""
        assert state.page_num == 0
        assert state.page_starts == [1] and state.next_start is None
        assert state.page_size == 10
        assert state.current_items == []
        assert state.selected_item is None
        assert state.cursor_position == 0
        assert state.view_mode == "entity_list"
        assert state.navigation_stack == []

    def test_handle_selection_entity_list(self):
        """Test selection handling in entity list mode."""
        explorer = CursorDatabaseExplorer("local", "realm_backend")
        explorer.state.view_mode = "entity_list"
        explorer.state.cursor_position = 0

        with patch.object(explorer, "refresh_data") as mock_refresh:
            explorer.handle_selection()

            assert explorer.state.entity_type == min(explorer._ggg_classes, key=lambda cls: cls.__name__)
            assert explorer.state.view_mode == "record_list"
            assert explorer.state.cursor_position == 0
            mock_refresh.assert_called_once()

    def test_handle_selection_record_list(self):
        """Test selection handling in record list mode."""
        explorer = CursorDatabaseExplorer("local", "realm_backend")
        explorer.state.view_mode = "record_list"
        explorer.state.cursor_position = 0
        explorer.state.current_items = [{"_id": "test1", "name": "Test Item"}]

        explorer.handle_selection()

        assert explorer.state.selected_item == {"_id": "test1", "name": "Test Item"}
        assert explorer.state.view_mode == "record_detail"
        assert explorer.state.cursor_position == 0

    def test_handle_back_navigation_simple(self):
        """Test simple back navigation without navigation stack."""
        explorer = CursorDatabaseExplorer("local", "realm_backend")
        explorer.state.view_mode = "record_detail"
        explorer.state.selected_item = {"_id": "test"}

        explorer.handle_back_navigation()

        assert explorer.state.view_mode == "record_list"
        assert explorer.state.selected_item is None
        assert explorer.state.cursor_position == 0

    def test_handle_back_navigation_with_stack(self):
        """Test back navigation with navigation stack."""
        explorer = CursorDatabaseExplorer("local", "realm_backend")
        explorer.state.navigation_stack = [
            {
                "entity_type": "users",
                "selected_item": {"_id": "user1"},
                "cursor_position": 2,
                "view_mode": "record_detail",
                "current_items": [{"_id": "user1"}],
            }
        ]

        explorer.handle_back_navigation()

        assert explorer.state.entity_type == "users"
        assert explorer.state.selected_item == {"_id": "user1"}
        assert explorer.state.cursor_position == 2
        assert explorer.state.view_mode == "record_detail"
        assert explorer.state.current_items == [{"_id": "user1"}]
        assert len(explorer.state.navigation_stack) == 0

    def test_relationship_drilling(self):
        """Test navigation into relationships."""
        explorer = CursorDatabaseExplorer("local", "realm_backend")
        explorer.state.selected_item = {"_id": "user1", "organization_id": "org1"}
        explorer.state.view_mode = "record_detail"
        explorer.state.cursor_position = 0
        user_class = next((cls for cls in explorer._ggg_classes if cls.__name__ == "User"), None)
        explorer.state.entity_type = user_class
        explorer.state.current_items = [{"_id": "user1"}]

        explorer.render_record_detail()

        if (
            hasattr(explorer.state, "navigable_items")
            and explorer.state.navigable_items
        ):
            org_nav_index = next(
                (
                    i
                    for i, item in enumerate(explorer.state.navigable_items)
                    if item.get("key") == "organization_id"
                ),
                0,
            )
            explorer.state.cursor_position = org_nav_index

            with patch.object(explorer, "list_entities") as mock_list:
                mock_list.return_value = {
                    "items": [{"_id": "org1", "name": "Test Org"}],
                    "start": 1,
                    "next": None,
                }

                explorer.handle_relationship_drilling()

                assert explorer.state.view_mode == "record_detail"
                assert explorer.state.entity_type.__name__ == "Organization"

    def test_render_entity_list(self):
        """Test entity list rendering."""
        explorer = CursorDatabaseExplorer("local", "realm_backend")
        explorer.state.cursor_position = 1

        content = explorer.render_entity_list()

        assert "Realm Database Explorer" in content
        assert "> " in content
        assert "Organization" in content

    def test_render_record_list(self):
        """Test record list rendering."""
        explorer = CursorDatabaseExplorer("local", "realm_backend")
        user_class = next((cls for cls in explorer._ggg_classes if cls.__name__ == "User"), None)
        explorer.state.entity_type = user_class
        explorer.state.current_items = [
            {"_id": "user1", "name": "Test User 1"},
            {"_id": "user2", "name": "Test User 2"},
        ]
        explorer.state.cursor_position = 0

        content = explorer.render_record_list()

        assert "User List" in content
        assert "> " in content
        assert "user1" in content
        assert "Test User 1" in content

    def test_render_record_detail(self):
        """Test record detail rendering."""
        explorer = CursorDatabaseExplorer("local", "realm_backend")
        user_class = next((cls for cls in explorer._ggg_classes if cls.__name__ == "User"), None)
        explorer.state.entity_type = user_class
        explorer.state.selected_item = {
            "_id": "user1",
            "name": "Test User",
            "email": "test@example.com",
            "relations": {"votes": [{"_id": "vote1"}]},
        }
        explorer.state.cursor_position = 0

        content = explorer.render_record_detail()

        assert "User Details" in content
        assert "ID: user1" in content
        assert "name: Test User" in content
        assert "email: test@example.com" in content
        assert "Relationships:" in content
        assert "votes: 1 items" in content


class TestDbGetCommand:
    """Test suite for db_get_command function."""

    USERS = [{"id": "system", "nickname": "System"}, {"id": "user_000", "nickname": "Member"}]

    def _get(self, realm, *args):
        with patch("realms.cli.commands.db.check_dfx_available", return_value=True), \
             patch("subprocess.run", side_effect=realm), \
             patch("builtins.print") as mock_print:
            db_get_command(*args)
        mock_print.assert_called_once()
        return json.loads(mock_print.call_args[0][0])

    def test_get_all_users(self):
        parsed = self._get(_realm({"User": self.USERS}), "User", None, "local", "realm_backend")

        assert [u["_id"] for u in parsed] == ["system", "user_000"]
        assert parsed[1] == {"_type": "User", "_id": "user_000", "id": "user_000", "nickname": "Member"}

    def test_get_specific_user_by_id(self):
        parsed = self._get(_realm({"User": self.USERS}), "User", "user_000", "local", "realm_backend")

        assert parsed["_id"] == "user_000"
        assert parsed["nickname"] == "Member"

    def test_get_case_insensitive_entity_type(self):
        parsed = self._get(_realm({"Transfer": [{"id": "t1", "amount": 100}]}), "transfer", None, "local", "realm_backend")

        assert len(parsed) == 1
        assert parsed[0]["_type"] == "Transfer"

    def test_get_invalid_entity_type(self):
        with patch("realms.cli.commands.db.check_dfx_available", return_value=True), \
             patch("subprocess.run", side_effect=_realm({})), \
             pytest.raises(typer.Exit) as exc_info:
            db_get_command("InvalidEntityType", None, "local", "realm_backend")

        assert exc_info.value.exit_code == 1

    def test_get_entity_id_not_found(self):
        with patch("realms.cli.commands.db.check_dfx_available", return_value=True), \
             patch("subprocess.run", side_effect=_realm({"User": self.USERS})), \
             pytest.raises(typer.Exit) as exc_info:
            db_get_command("User", "999", "local", "realm_backend")

        assert exc_info.value.exit_code == 1

    def test_get_connection_error(self):
        """Test error handling when backend connection fails."""
        with patch("realms.cli.commands.db.check_dfx_available", return_value=True), \
             patch("subprocess.run") as mock_run, \
             pytest.raises(typer.Exit) as exc_info:
            mock_run.side_effect = Exception("Connection failed")

            db_get_command("User", None, "local", "realm_backend")

        assert exc_info.value.exit_code == 1

    def test_get_with_pagination(self):
        users = [{"id": f"user{i}"} for i in range(150)]
        realm = _realm({"User": users})

        parsed = self._get(realm, "User", None, "local", "realm_backend")

        assert [u["_id"] for u in parsed] == [u["id"] for u in users]
        assert [args for _, name, args in realm.calls if name == "realm_export"] == [
            {"entity": "User", "from": 1, "count": 100},
            {"entity": "User", "from": 101, "count": 100},
        ]

    def test_get_backend_error_response(self):
        with patch("realms.cli.commands.db.check_dfx_available", return_value=True), \
             patch("subprocess.run", side_effect=_realm({}, export_error="db.export denied")), \
             pytest.raises(typer.Exit) as exc_info:
            db_get_command("User", None, "local", "realm_backend")

        assert exc_info.value.exit_code == 1


class TestDfxAvailability:
    """Test suite for dfx availability checking."""

    def test_check_dfx_available_when_installed(self):
        """Test check_dfx_available returns True when dfx is installed."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value.returncode = 0
            mock_run.return_value.stdout = "dfx 0.29.0"

            result = check_dfx_available()

            assert result is True
            mock_run.assert_called_once()
            assert mock_run.call_args[0][0] == ["dfx", "--version"]

    def test_check_dfx_available_when_not_installed(self):
        """Test check_dfx_available returns False when dfx is not installed."""
        with patch("subprocess.run") as mock_run:
            mock_run.side_effect = FileNotFoundError("dfx not found")

            result = check_dfx_available()

            assert result is False

    def test_check_dfx_available_when_command_fails(self):
        """Test check_dfx_available returns False when dfx command fails."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value.returncode = 1

            result = check_dfx_available()

            assert result is False

    def test_require_dfx_exits_when_not_available(self):
        """Test require_dfx exits with code 1 and shows user-friendly message when dfx is not available."""
        with patch("realms.cli.commands.db.check_dfx_available") as mock_check, \
             patch("realms.cli.commands.db.console.print") as mock_print, \
             pytest.raises(typer.Exit) as exc_info:
            mock_check.return_value = False

            require_dfx()

        assert exc_info.value.exit_code == 1
        # Verify user-friendly message was printed
        print_calls = [str(call) for call in mock_print.call_args_list]
        assert any("dfx is not installed" in str(call) for call in print_calls)

    def test_require_dfx_passes_when_available(self):
        """Test require_dfx does nothing when dfx is available."""
        with patch("realms.cli.commands.db.check_dfx_available") as mock_check:
            mock_check.return_value = True

            # Should not raise
            require_dfx()

    def test_db_get_command_checks_dfx_first(self):
        """Test that db_get_command checks for dfx before doing anything else."""
        with patch("realms.cli.commands.db.check_dfx_available") as mock_check, \
             patch("realms.cli.commands.db.console.print"), \
             pytest.raises(typer.Exit) as exc_info:
            mock_check.return_value = False

            db_get_command("User", None, "local", "realm_backend")

        assert exc_info.value.exit_code == 1
        mock_check.assert_called_once()


class TestDbSchemaCommand:
    """Test suite for db_schema_command function."""

    def test_schema_returns_valid_json(self):
        """Test that db_schema_command outputs valid JSON with entity schema."""
        with patch("builtins.print") as mock_print:
            db_schema_command("local", "realm_backend")

            # Check that JSON was printed
            mock_print.assert_called_once()
            output = mock_print.call_args[0][0]
            
            # Should be valid JSON
            schema = json.loads(output)
            
            # Should have entities key
            assert "entities" in schema
            assert isinstance(schema["entities"], dict)

    def test_schema_includes_common_entity_types(self):
        """Test that schema includes common GGG entity types."""
        with patch("builtins.print") as mock_print:
            db_schema_command("local", "realm_backend")

            output = mock_print.call_args[0][0]
            schema = json.loads(output)
            
            entities = schema["entities"]
            
            # Check for some common entity types
            expected_entities = ["User", "Organization", "Transfer", "Notification", "Proposal"]
            for entity_name in expected_entities:
                assert entity_name in entities, f"Expected entity '{entity_name}' not found in schema"

    def test_schema_entity_has_fields_and_relationships(self):
        """Test that each entity in schema has fields and relationships keys."""
        with patch("builtins.print") as mock_print:
            db_schema_command("local", "realm_backend")

            output = mock_print.call_args[0][0]
            schema = json.loads(output)
            
            # Check structure of at least one entity
            for entity_name, entity_schema in schema["entities"].items():
                assert "fields" in entity_schema, f"Entity '{entity_name}' missing 'fields'"
                assert "relationships" in entity_schema, f"Entity '{entity_name}' missing 'relationships'"
                assert isinstance(entity_schema["fields"], dict)
                assert isinstance(entity_schema["relationships"], dict)
                break  # Just check one entity

    def test_schema_does_not_require_dfx(self):
        """Test that db_schema_command works without dfx (uses local GGG definitions)."""
        # Mock subprocess.run to simulate dfx not being available
        with patch("subprocess.run") as mock_run, \
             patch("builtins.print") as mock_print:
            mock_run.side_effect = FileNotFoundError("dfx not found")

            # Should still work because schema only uses local GGG classes
            db_schema_command("local", "realm_backend")

            # Should have printed valid schema
            mock_print.assert_called_once()
            output = mock_print.call_args[0][0]
            schema = json.loads(output)
            assert "entities" in schema
