from pathlib import Path
from types import SimpleNamespace
import io
import unittest
from unittest.mock import MagicMock, patch

import dropbox_integration
import supabase_backend


ROOT = Path(__file__).resolve().parents[1]


class FakeCursor:
    def __init__(self):
        self.params = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, _sql, params=None):
        self.params = params

    def fetchone(self):
        return {
            "id": "asset-1",
            "dropbox_file_id": self.params[0],
            "dropbox_path": self.params[1],
            "name": self.params[2],
            "file_extension": self.params[3],
            "size": self.params[4],
            "asset_type": self.params[5],
            "status": self.params[6],
            "uploaded_by_user_name": self.params[7],
            "uploaded_by_user_email": self.params[8],
        }


class FakeConnection:
    def __init__(self):
        self.cursor_obj = FakeCursor()
        self.committed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def cursor(self):
        return self.cursor_obj

    def commit(self):
        self.committed = True


class DropboxIntegrationTests(unittest.TestCase):
    def test_missing_mapped_psd_is_actionable_without_treating_access_denial_as_missing(self):
        from dropbox.exceptions import ApiError
        from dropbox.files import GetMetadataError, LookupError
        client=MagicMock()
        with patch.object(dropbox_integration,'team_space_client',return_value=client):
            client.files_get_metadata.side_effect=ApiError('fixture',GetMetadataError.path(LookupError.not_found),None,None)
            with self.assertRaisesRegex(dropbox_integration.DropboxOriginalDownloadError,'mapped PSD is missing'):
                dropbox_integration.psd_open_metadata('synthetic-token','id:synthetic',include_preview=False)
            client.files_get_metadata.side_effect=ApiError('fixture',GetMetadataError.path(LookupError.restricted_content),None,None)
            with self.assertRaises(dropbox_integration.DropboxApiError):
                dropbox_integration.psd_open_metadata('synthetic-token','id:synthetic',include_preview=False)

    def test_metadata_preserves_stable_file_and_folder_ids(self):
        client = MagicMock()
        client.files_get_metadata.return_value = {'.tag':'folder','id':'id:AbCd-_12'}
        with patch.object(dropbox_integration, 'team_space_client', return_value=client):
            result = dropbox_integration.get_file_metadata('token', 'id:AbCd-_12')
        self.assertEqual(result['id'], 'id:AbCd-_12')
        client.files_get_metadata.assert_called_once_with('id:AbCd-_12',include_media_info=False,include_deleted=False)

    def test_metadata_rejects_malformed_id_before_provider_request(self):
        with patch.object(dropbox_integration, 'team_space_client') as provider:
            for target in ('id:', 'id:abc/other', 'id:abc\\other', 'id:abc?query'):
                with self.subTest(target=target), self.assertRaises(ValueError):
                    dropbox_integration.get_file_metadata('token', target)
            provider.assert_not_called()

    def test_strict_missing_metadata_distinguishes_absence_from_denied_access(self):
        from dropbox.exceptions import ApiError
        from dropbox.files import GetMetadataError, LookupError

        client = MagicMock()
        with patch.object(dropbox_integration, 'team_space_client', return_value=client):
            client.files_get_metadata.side_effect = ApiError(
                'request', GetMetadataError.path(LookupError.not_found), None, None)
            self.assertIsNone(dropbox_integration.get_metadata_if_exists('token', 'id:folder', missing_only=True))
            client.files_get_metadata.side_effect = ApiError(
                'request', GetMetadataError.path(LookupError.restricted_content), None, None)
            with self.assertRaises(dropbox_integration.DropboxApiError):
                dropbox_integration.get_metadata_if_exists('token', 'id:folder', missing_only=True)

    def test_product_upload_adapter_resolves_real_folder_id(self):
        from product_upload_services import Dropbox
        folder={'.tag':'folder','id':'id:AbCd-_12','path_display':'/Sportscave Team Folder/04_OUTPUT/product-images'}
        client=MagicMock();client.files_get_metadata.return_value=folder
        provider=Dropbox.__new__(Dropbox);provider.api=dropbox_integration;provider.token='token';provider.context={'root_path':'/Sportscave Team Folder'}
        with patch.object(dropbox_integration,'team_space_client',return_value=client):
            self.assertEqual(provider.mockups(),dict(id=folder['id'],path=folder['path_display']))
            self.assertEqual(provider.metadata_if_present(folder['id']),folder)
        self.assertEqual([c.args[0] for c in client.files_get_metadata.call_args_list],[folder['path_display'],folder['id'],folder['id']])

    def setUp(self):
        dropbox_integration.clear_team_space_client_cache()

    def tearDown(self):
        dropbox_integration.clear_team_space_client_cache()

    def test_missing_env_vars_are_reported(self):
        config = {"app_key": "", "app_secret": "secret", "redirect_uri": ""}

        self.assertEqual(
            dropbox_integration.missing_config_keys(config),
            ("DROPBOX_APP_KEY", "DROPBOX_REDIRECT_URI"),
        )

    def test_server_config_requires_refresh_or_access_token(self):
        config = {
            "app_key": "app-key",
            "app_secret": "secret",
            "redirect_uri": "",
            "refresh_token": "",
            "access_token": "",
        }

        self.assertEqual(
            dropbox_integration.missing_server_config_keys(config),
            ("DROPBOX_REFRESH_TOKEN", "DROPBOX_ACCESS_TOKEN"),
        )

    def test_dropbox_config_reads_access_token_from_environment(self):
        with patch.dict(
            "os.environ",
            {"DROPBOX_ACCESS_TOKEN": "temporary-access-token"},
        ):
            config = dropbox_integration.dropbox_config()

        self.assertEqual(config["access_token"], "temporary-access-token")

    def test_valid_refresh_token_is_preferred_over_access_token(self):
        config = {
            "app_key": "app-key",
            "app_secret": "app-secret",
            "refresh_token": "refresh-token",
            "access_token": "fallback-token",
        }
        account = {"email": "files@sportscave.test"}

        with patch.object(
            dropbox_integration,
            "refresh_access_token",
            return_value="short-access-token",
        ) as refresh, patch.object(
            dropbox_integration,
            "get_current_account",
            return_value=account,
        ) as get_account:
            auth = dropbox_integration.resolve_server_auth(config)

        refresh.assert_called_once_with("refresh-token", config)
        get_account.assert_called_once_with("short-access-token")
        self.assertEqual(auth["source"], "refresh_token")
        self.assertEqual(auth["access_token"], "short-access-token")
        self.assertEqual(auth["account"], account)

    def test_invalid_refresh_token_falls_back_to_access_token(self):
        config = {
            "app_key": "app-key",
            "app_secret": "app-secret",
            "refresh_token": "invalid-refresh-token",
            "access_token": "fallback-token",
        }

        with patch.object(
            dropbox_integration,
            "refresh_access_token",
            side_effect=dropbox_integration.DropboxApiError("invalid_grant"),
        ), patch.object(
            dropbox_integration,
            "get_current_account",
            return_value={"email": "files@sportscave.test"},
        ) as get_account:
            auth = dropbox_integration.resolve_server_auth(config)

        get_account.assert_called_once_with("fallback-token")
        self.assertEqual(auth["source"], "access_token")
        self.assertEqual(auth["access_token"], "fallback-token")

    def test_missing_refresh_token_uses_access_token(self):
        config = {
            "app_key": "app-key",
            "app_secret": "app-secret",
            "refresh_token": "",
            "access_token": "fallback-token",
        }

        with patch.object(dropbox_integration, "refresh_access_token") as refresh, patch.object(
            dropbox_integration,
            "get_current_account",
            return_value={"email": "files@sportscave.test"},
        ):
            auth = dropbox_integration.resolve_server_auth(config)

        refresh.assert_not_called()
        self.assertEqual(auth["source"], "access_token")

    def test_missing_or_invalid_server_tokens_raise_sanitized_failure(self):
        with self.assertRaisesRegex(
            dropbox_integration.DropboxConfigError,
            "server credentials are not configured",
        ):
            dropbox_integration.resolve_server_auth(
                {"app_key": "", "app_secret": "", "refresh_token": "", "access_token": ""}
            )

        config = {
            "app_key": "app-key",
            "app_secret": "app-secret",
            "refresh_token": "secret-refresh-value",
            "access_token": "secret-access-value",
        }
        with patch.object(
            dropbox_integration,
            "refresh_access_token",
            side_effect=dropbox_integration.DropboxApiError("invalid refresh"),
        ), patch.object(
            dropbox_integration,
            "get_current_account",
            side_effect=dropbox_integration.DropboxApiError("expired access"),
        ), self.assertRaises(dropbox_integration.DropboxApiError) as raised:
            dropbox_integration.resolve_server_auth(config)

        message = str(raised.exception)
        self.assertEqual(message, "Dropbox server credentials could not be verified.")
        self.assertNotIn("secret-refresh-value", message)
        self.assertNotIn("secret-access-value", message)

    def test_configured_root_path_defaults_and_can_be_overridden(self):
        self.assertEqual(
            dropbox_integration.configured_root_path({"root_path": ""}),
            "/Sportscave Team Folder",
        )
        self.assertEqual(
            dropbox_integration.configured_root_path({"root_path": "/Team Files"}),
            "/Team Files",
        )

    def test_oauth_url_requests_offline_refresh_token(self):
        config = {
            "app_key": "app-key",
            "app_secret": "app-secret",
            "redirect_uri": "https://example.test/dropbox/callback",
        }

        url = dropbox_integration.build_authorization_url("state-1", config)

        self.assertIn("token_access_type=offline", url)
        self.assertIn("response_type=code", url)
        self.assertIn("state=state-1", url)
        self.assertIn("redirect_uri=https%3A%2F%2Fexample.test%2Fdropbox%2Fcallback", url)

    def test_upload_path_uses_selected_team_folder(self):
        path = dropbox_integration.dropbox_upload_path("research_images", "hero.jpg")

        self.assertEqual(path, "/Sportscave Team Folder/09 Research Images/hero.jpg")

    def test_paths_are_normalized_for_dropbox(self):
        self.assertEqual(
            dropbox_integration.normalize_dropbox_path(
                "\\Sports Cave OS Assets\\05 Mockups\\"
            ),
            "/Sports Cave OS Assets/05 Mockups",
        )
        self.assertEqual(dropbox_integration.normalize_dropbox_path("/"), "")
        with self.assertRaises(ValueError):
            dropbox_integration.normalize_dropbox_path("/Sports Cave OS Assets/../Private")

    def test_folder_upload_paths_preserve_structure_and_block_traversal(self):
        self.assertEqual(
            dropbox_integration.sanitize_relative_upload_path(
                "Campaign/Hero Images/hero.jpg"
            ),
            "Campaign/Hero Images/hero.jpg",
        )
        self.assertEqual(
            dropbox_integration.join_upload_path(
                "/Sportscave Team Folder/03_ASSETS",
                "Campaign/Hero Images/hero.jpg",
            ),
            "/Sportscave Team Folder/03_ASSETS/Campaign/Hero Images/hero.jpg",
        )
        for unsafe_path in ("../private.jpg", "Campaign/../../private.jpg", "/private.jpg"):
            with self.assertRaises(ValueError):
                dropbox_integration.sanitize_relative_upload_path(unsafe_path)

    def test_small_stream_upload_uses_current_team_space_client(self):
        client = MagicMock()
        client.files_upload.return_value = {
            ".tag": "file",
            "id": "id:hero",
            "name": "hero.jpg",
            "path_display": "/Sportscave Team Folder/hero.jpg",
            "size": 4,
        }
        sdk = SimpleNamespace(
            files=SimpleNamespace(
                WriteMode=SimpleNamespace(add="add", overwrite="overwrite")
            )
        )
        with patch.object(
            dropbox_integration,
            "get_metadata_if_exists",
            return_value=None,
        ), patch.object(
            dropbox_integration,
            "team_space_client",
            return_value=client,
        ), patch.object(dropbox_integration, "_dropbox_sdk", return_value=sdk):
            metadata = dropbox_integration.upload_stream(
                "token",
                "/Sportscave Team Folder/hero.jpg",
                io.BytesIO(b"hero"),
                size=4,
            )

        self.assertEqual(metadata["id"], "id:hero")
        client.files_upload.assert_called_once_with(
            b"hero",
            "/Sportscave Team Folder/hero.jpg",
            mode="add",
            autorename=False,
            mute=False,
        )

    def test_large_stream_upload_uses_chunked_upload_session(self):
        class Cursor:
            def __init__(self, session_id, offset):
                self.session_id = session_id
                self.offset = offset

        class Commit:
            def __init__(self, **kwargs):
                self.__dict__.update(kwargs)

        client = MagicMock()
        client.files_upload_session_start.return_value = SimpleNamespace(session_id="session-1")
        client.files_upload_session_finish.return_value = {
            ".tag": "file",
            "name": "large.psd",
            "size": 10,
        }
        sdk = SimpleNamespace(
            files=SimpleNamespace(
                WriteMode=SimpleNamespace(add="add", overwrite="overwrite"),
                UploadSessionCursor=Cursor,
                CommitInfo=Commit,
            )
        )
        progress = []
        with patch.object(
            dropbox_integration,
            "get_metadata_if_exists",
            return_value=None,
        ), patch.object(
            dropbox_integration,
            "team_space_client",
            return_value=client,
        ), patch.object(dropbox_integration, "_dropbox_sdk", return_value=sdk):
            metadata = dropbox_integration.upload_stream(
                "token",
                "/Sportscave Team Folder/large.psd",
                io.BytesIO(b"0123456789"),
                size=10,
                simple_limit=4,
                chunk_size=4,
                progress_callback=lambda uploaded, total: progress.append((uploaded, total)),
            )

        self.assertEqual(metadata["name"], "large.psd")
        client.files_upload.assert_not_called()
        client.files_upload_session_start.assert_called_once_with(b"0123")
        self.assertEqual(client.files_upload_session_append_v2.call_args.args[0], b"4567")
        self.assertEqual(client.files_upload_session_finish.call_args.args[0], b"89")
        self.assertEqual(progress[-1], (10, 10))

    def test_incremental_upload_session_helpers_use_the_rooted_team_space_client(self):
        class Cursor:
            def __init__(self, **kwargs):
                self.__dict__.update(kwargs)

        class Commit:
            def __init__(self, **kwargs):
                self.__dict__.update(kwargs)

        client = MagicMock()
        client.files_upload_session_start.return_value = SimpleNamespace(session_id="session-1")
        client.files_upload_session_finish.return_value = {
            ".tag": "file",
            "name": "large.psd",
            "size": 10,
        }
        sdk = SimpleNamespace(
            files=SimpleNamespace(
                WriteMode=SimpleNamespace(add="add", overwrite="overwrite"),
                UploadSessionCursor=Cursor,
                CommitInfo=Commit,
            )
        )
        with patch.object(
            dropbox_integration,
            "team_space_client",
            return_value=client,
        ) as rooted_client, patch.object(
            dropbox_integration,
            "_dropbox_sdk",
            return_value=sdk,
        ):
            session_id = dropbox_integration.start_upload_session("token", b"0123")
            offset = dropbox_integration.append_upload_session(
                "token", session_id, 4, b"4567"
            )
            metadata = dropbox_integration.finish_upload_session(
                "token",
                session_id,
                8,
                b"89",
                "/Sportscave Team Folder/large.psd",
                mode="add",
            )

        self.assertEqual(session_id, "session-1")
        self.assertEqual(offset, 8)
        self.assertEqual(metadata["name"], "large.psd")
        self.assertEqual(rooted_client.call_count, 3)
        client.files_upload_session_start.assert_called_once_with(b"0123")
        self.assertEqual(client.files_upload_session_append_v2.call_args.args[0], b"4567")
        self.assertEqual(client.files_upload_session_finish.call_args.args[0], b"89")

    def test_incremental_upload_session_helpers_reject_oversized_chunks(self):
        oversized = b"x" * (dropbox_integration.DROPBOX_UPLOAD_CHUNK_SIZE + 1)

        with self.assertRaises(ValueError):
            dropbox_integration.start_upload_session("token", oversized)

    def test_dropbox_error_preserves_upload_session_correct_offset(self):
        offset_error = SimpleNamespace(correct_offset=24)
        api_error = MagicMock()
        api_error.is_incorrect_offset.return_value = True
        api_error.get_incorrect_offset.return_value = offset_error
        original = SimpleNamespace(error=api_error)
        original.__str__ = lambda _self: "incorrect_offset"

        wrapped = dropbox_integration._dropbox_error(original)

        self.assertEqual(wrapped.correct_offset, 24)

    def test_upload_stream_has_no_default_application_file_size_cap(self):
        source = (ROOT / "dropbox_integration.py").read_text(encoding="utf-8")
        upload_stream = source[
            source.index("def upload_stream(") : source.index("\n\ndef start_upload_session")
        ]

        self.assertIn("max_bytes=None", upload_stream)
        self.assertNotIn("DROPBOX_MAX_UPLOAD_BYTES", source)

    def test_upload_batch_preserves_nested_paths_and_partial_success(self):
        items = [
            {"relative_path": "Campaign/hero.jpg", "data": b"hero", "size": 4},
            {"relative_path": "Campaign/detail.jpg", "data": b"detail", "size": 6},
        ]
        with patch.object(
            dropbox_integration,
            "ensure_relative_folders",
        ) as ensure_folders, patch.object(
            dropbox_integration,
            "upload_stream",
            side_effect=[
                {".tag": "file", "name": "hero.jpg"},
                dropbox_integration.DropboxApiError("upload failed"),
            ],
        ) as upload_stream:
            result = dropbox_integration.upload_batch(
                "token",
                "/Sportscave Team Folder/03_ASSETS",
                items,
                conflict="keep_both",
            )

        self.assertEqual(len(result["successes"]), 1)
        self.assertEqual(result["successes"][0]["relative_path"], "Campaign/hero.jpg")
        self.assertEqual(len(result["failures"]), 1)
        self.assertEqual(result["failures"][0]["relative_path"], "Campaign/detail.jpg")
        self.assertEqual(ensure_folders.call_count, 2)
        self.assertEqual(
            upload_stream.call_args_list[0].args[1],
            "/Sportscave Team Folder/03_ASSETS/Campaign/hero.jpg",
        )

    def test_conflict_choices_never_overwrite_without_explicit_replace(self):
        existing = {".tag": "file", "name": "hero.jpg"}
        with patch.object(
            dropbox_integration,
            "get_metadata_if_exists",
            return_value=existing,
        ):
            self.assertIsNone(
                dropbox_integration.resolve_upload_destination(
                    "token",
                    "/Sportscave Team Folder/hero.jpg",
                    "cancel",
                )
            )
            replaced = dropbox_integration.resolve_upload_destination(
                "token",
                "/Sportscave Team Folder/hero.jpg",
                "replace",
            )

        self.assertEqual(replaced["mode"], "overwrite")
        with patch.object(
            dropbox_integration,
            "get_metadata_if_exists",
            return_value=existing,
        ), patch.object(
            dropbox_integration,
            "numbered_path",
            return_value="/Sportscave Team Folder/hero (1).jpg",
        ):
            kept = dropbox_integration.resolve_upload_destination(
                "token",
                "/Sportscave Team Folder/hero.jpg",
                "keep_both",
            )
        self.assertEqual(kept["path"], "/Sportscave Team Folder/hero (1).jpg")

    def test_new_folder_and_rename_use_rooted_client(self):
        client = MagicMock()
        client.files_create_folder_v2.return_value = SimpleNamespace(
            metadata={
                ".tag": "folder",
                "name": "Campaign",
                "path_display": "/Sportscave Team Folder/Campaign",
            }
        )
        client.files_move_v2.return_value = SimpleNamespace(
            metadata={
                ".tag": "folder",
                "name": "Campaign 2026",
                "path_display": "/Sportscave Team Folder/Campaign 2026",
            }
        )
        with patch.object(
            dropbox_integration,
            "get_metadata_if_exists",
            return_value=None,
        ), patch.object(
            dropbox_integration,
            "path_exists",
            return_value=False,
        ), patch.object(
            dropbox_integration,
            "team_space_client",
            return_value=client,
        ):
            created = dropbox_integration.create_folder(
                "token",
                "/Sportscave Team Folder",
                "Campaign",
            )
            renamed = dropbox_integration.rename_path(
                "token",
                "/Sportscave Team Folder/Campaign",
                "Campaign 2026",
                root_path="/Sportscave Team Folder",
            )

        self.assertEqual(created["name"], "Campaign")
        self.assertEqual(renamed["name"], "Campaign 2026")
        client.files_create_folder_v2.assert_called_once_with(
            "/Sportscave Team Folder/Campaign",
            autorename=False,
        )
        client.files_move_v2.assert_called_once_with(
            "/Sportscave Team Folder/Campaign",
            "/Sportscave Team Folder/Campaign 2026",
            autorename=False,
            allow_shared_folder=False,
        )

    def test_recoverable_delete_uses_team_space_client_and_protects_root(self):
        client = MagicMock()
        client.files_delete_v2.return_value = SimpleNamespace(
            metadata={
                ".tag": "file",
                "name": "Old artwork.psd",
                "path_display": "/Sportscave Team Folder/Old artwork.psd",
            }
        )
        with patch.object(
            dropbox_integration,
            "team_space_client",
            return_value=client,
        ):
            result = dropbox_integration.delete_path_recoverable(
                "token",
                "/Sportscave Team Folder/Old artwork.psd",
                root_path="/Sportscave Team Folder",
            )

        client.files_delete_v2.assert_called_once_with(
            "/Sportscave Team Folder/Old artwork.psd"
        )
        self.assertEqual(result["name"], "Old artwork.psd")
        with self.assertRaises(ValueError):
            dropbox_integration.delete_path_recoverable(
                "token",
                "/Sportscave Team Folder",
                root_path="/Sportscave Team Folder",
            )

    def test_folder_entries_sort_folders_first_then_by_name(self):
        entries = [
            {".tag": "file", "name": "Alpha.pdf"},
            {".tag": "folder", "name": "Zulu"},
            {".tag": "folder", "name": "Brand"},
            {".tag": "file", "name": "Beta.psd"},
        ]

        sorted_entries = dropbox_integration.sort_folder_entries(entries)

        self.assertEqual(
            [entry["name"] for entry in sorted_entries],
            ["Brand", "Zulu", "Alpha.pdf", "Beta.psd"],
        )

    def test_list_folder_uses_current_folder_only_and_is_bounded(self):
        client = MagicMock()
        client.files_list_folder.return_value = SimpleNamespace(
            entries=[{".tag": "folder", "name": "05 Mockups"}],
            has_more=False,
            cursor="",
        )
        with patch.object(dropbox_integration, "team_space_client", return_value=client):
            entries = dropbox_integration.list_folder(
                "access-token",
                "/Sports Cave OS Assets",
            )

        self.assertEqual(entries[0]["name"], "05 Mockups")
        client.files_list_folder.assert_called_once_with(
            "/Sports Cave OS Assets",
            recursive=False,
            include_deleted=False,
            include_media_info=False,
            limit=2000,
        )

    def test_list_folder_uses_dropbox_pagination_without_recursive_scan(self):
        first_page = SimpleNamespace(
            entries=[{".tag": "folder", "name": "01 Artwork"}],
            has_more=True,
            cursor="cursor-1",
        )
        second_page = SimpleNamespace(
            entries=[{".tag": "file", "name": "collector.pdf"}],
            has_more=False,
            cursor="",
        )
        client = MagicMock()
        client.files_list_folder.return_value = first_page
        client.files_list_folder_continue.return_value = second_page
        with patch.object(dropbox_integration, "team_space_client", return_value=client):
            entries = dropbox_integration.list_folder(
                "access-token",
                "/Sportscave Team Folder",
                max_entries=10,
            )

        self.assertEqual([entry["name"] for entry in entries], ["01 Artwork", "collector.pdf"])
        client.files_list_folder.assert_called_once_with(
            "/Sportscave Team Folder",
            recursive=False,
            include_deleted=False,
            include_media_info=False,
            limit=10,
        )
        client.files_list_folder_continue.assert_called_once_with("cursor-1")

    def test_team_space_client_selects_account_root_namespace(self):
        account = SimpleNamespace(
            account_id="dbid:account",
            email="hello@sportscave.com.au",
            name=SimpleNamespace(display_name="Sports Cave", familiar_name="Sports Cave"),
            root_info=SimpleNamespace(root_namespace_id="team-root-123"),
        )
        rooted_client = object()
        base_client = MagicMock()
        base_client.users_get_current_account.return_value = account
        base_client.with_path_root.return_value = rooted_client
        path_root = object()
        sdk = SimpleNamespace(
            common=SimpleNamespace(
                PathRoot=SimpleNamespace(root=MagicMock(return_value=path_root))
            )
        )

        with patch.object(
            dropbox_integration,
            "_new_dropbox_client",
            return_value=base_client,
        ), patch.object(dropbox_integration, "_dropbox_sdk", return_value=sdk):
            client = dropbox_integration.team_space_client("short-access-token", force=True)

        self.assertIs(client, rooted_client)
        base_client.users_get_current_account.assert_called_once_with()
        sdk.common.PathRoot.root.assert_called_once_with("team-root-123")
        base_client.with_path_root.assert_called_once_with(path_root)

    def test_team_space_client_cache_avoids_repeated_account_lookup(self):
        account = SimpleNamespace(
            account_id="dbid:account",
            email="hello@sportscave.com.au",
            name=SimpleNamespace(display_name="Sports Cave", familiar_name="Sports Cave"),
            root_info=SimpleNamespace(root_namespace_id="team-root-123"),
        )
        rooted_client = object()
        base_client = MagicMock()
        base_client.users_get_current_account.return_value = account
        base_client.with_path_root.return_value = rooted_client
        sdk = SimpleNamespace(
            common=SimpleNamespace(
                PathRoot=SimpleNamespace(root=MagicMock(return_value="root-selector"))
            )
        )

        with patch.object(
            dropbox_integration,
            "_new_dropbox_client",
            return_value=base_client,
        ), patch.object(dropbox_integration, "_dropbox_sdk", return_value=sdk):
            first = dropbox_integration.team_space_client("same-session-token")
            second = dropbox_integration.team_space_client("same-session-token")

        self.assertIs(first, rooted_client)
        self.assertIs(second, rooted_client)
        base_client.users_get_current_account.assert_called_once_with()
        base_client.with_path_root.assert_called_once_with("root-selector")

    def test_rooted_client_is_reused_for_navigation_metadata_preview_and_upload(self):
        root_result = SimpleNamespace(
            entries=[{".tag": "folder", "name": "05 Mockups"}],
            has_more=False,
            cursor="",
        )
        child_result = SimpleNamespace(
            entries=[{".tag": "file", "name": "mockup.jpg"}],
            has_more=False,
            cursor="",
        )
        client = MagicMock()
        client.files_list_folder.side_effect = [root_result, child_result]
        client.files_get_metadata.return_value = {
            ".tag": "file",
            "name": "mockup.jpg",
        }
        client.files_get_temporary_link.return_value = SimpleNamespace(
            link="https://dropbox.test/mockup.jpg"
        )
        client.files_upload.return_value = {
            ".tag": "file",
            "name": "new.jpg",
            "path_display": "/Sportscave Team Folder/05 Mockups/new.jpg",
        }
        sdk = SimpleNamespace(files=SimpleNamespace(WriteMode=SimpleNamespace(add="add")))

        with patch.object(
            dropbox_integration,
            "team_space_client",
            return_value=client,
        ) as rooted, patch.object(dropbox_integration, "_dropbox_sdk", return_value=sdk):
            dropbox_integration.list_folder("token", "/Sportscave Team Folder")
            dropbox_integration.list_folder("token", "/Sportscave Team Folder/05 Mockups")
            details = dropbox_integration.file_open_details(
                "token",
                "/Sportscave Team Folder/05 Mockups/mockup.jpg",
            )
            uploaded = dropbox_integration.upload_file(
                "token",
                "/Sportscave Team Folder/05 Mockups/new.jpg",
                b"image-data",
            )

        self.assertEqual(rooted.call_count, 5)
        self.assertEqual(details["temporary_link"], "https://dropbox.test/mockup.jpg")
        self.assertEqual(uploaded["name"], "new.jpg")
        self.assertEqual(
            [call.args[0] for call in client.files_list_folder.call_args_list],
            [
                "/Sportscave Team Folder",
                "/Sportscave Team Folder/05 Mockups",
            ],
        )
        client.files_get_metadata.assert_called_once_with(
            "/Sportscave Team Folder/05 Mockups/mockup.jpg",
            include_media_info=False,
            include_deleted=False,
        )
        client.files_get_temporary_link.assert_called_once_with(
            "/Sportscave Team Folder/05 Mockups/mockup.jpg"
        )
        client.files_upload.assert_called_once_with(
            b"image-data",
            "/Sportscave Team Folder/05 Mockups/new.jpg",
            mode="add",
            autorename=True,
            mute=False,
        )

    def test_find_team_folder_resolves_real_dropbox_metadata(self):
        metadata = {
            ".tag": "folder",
            "name": "Sportscave Team Folder",
            "path_display": "/Sportscave Team Folder",
        }
        with patch.object(
            dropbox_integration,
            "get_file_metadata",
            return_value=metadata,
        ) as get_metadata, patch.object(
            dropbox_integration,
            "list_folder",
        ) as list_folder:
            path = dropbox_integration.find_team_folder("access-token")

        self.assertEqual(path, "/Sportscave Team Folder")
        get_metadata.assert_called_once_with("access-token", "/Sportscave Team Folder")
        list_folder.assert_not_called()

    def test_find_team_folder_can_match_display_case_from_root_listing(self):
        with patch.object(
            dropbox_integration,
            "get_file_metadata",
            side_effect=dropbox_integration.DropboxApiError("path/not_found/"),
        ), patch.object(
            dropbox_integration,
            "list_folder",
            return_value=[
                {
                    ".tag": "folder",
                    "name": "SPORTSCAVE TEAM FOLDER",
                    "path_display": "/SPORTSCAVE TEAM FOLDER",
                }
            ],
        ):
            path = dropbox_integration.find_team_folder("access-token")

        self.assertEqual(path, "/SPORTSCAVE TEAM FOLDER")

    def test_missing_team_folder_reports_possible_app_folder_restriction(self):
        with patch.object(
            dropbox_integration,
            "get_file_metadata",
            side_effect=dropbox_integration.DropboxApiError("path/not_found/"),
        ), patch.object(dropbox_integration, "list_folder", return_value=[]):
            with self.assertRaises(dropbox_integration.DropboxFolderAccessError) as raised:
                dropbox_integration.find_team_folder("access-token")

        self.assertEqual(raised.exception.reason, "not_visible")
        self.assertIn("App Folder access", str(raised.exception))

    def test_team_folder_permission_error_is_distinct_from_empty_folder(self):
        with patch.object(
            dropbox_integration,
            "get_file_metadata",
            side_effect=dropbox_integration.DropboxApiError("path/no_permission/"),
        ), patch.object(
            dropbox_integration,
            "list_folder",
            side_effect=dropbox_integration.DropboxApiError("missing_scope/files.metadata.read"),
        ):
            with self.assertRaises(dropbox_integration.DropboxFolderAccessError) as raised:
                dropbox_integration.find_team_folder("access-token")

        self.assertEqual(raised.exception.reason, "permission")
        self.assertIn("permission", str(raised.exception).casefold())

    def test_breadcrumbs_stay_inside_team_folder(self):
        items = dropbox_integration.breadcrumb_items(
            "/Sportscave Team Folder/05 Mockups/Final",
            "/Sportscave Team Folder",
        )

        self.assertEqual(
            items,
            (
                ("Files", ""),
                ("Sportscave Team Folder", "/Sportscave Team Folder"),
                ("05 Mockups", "/Sportscave Team Folder/05 Mockups"),
                ("Final", "/Sportscave Team Folder/05 Mockups/Final"),
            ),
        )
        self.assertTrue(
            dropbox_integration.path_is_within_root(
                "/Sportscave Team Folder/05 Mockups",
                "/Sportscave Team Folder",
            )
        )
        self.assertFalse(
            dropbox_integration.path_is_within_root(
                "/Other Folder",
                "/Sportscave Team Folder",
            )
        )

    def test_temporary_link_helper_is_used_for_file_open(self):
        metadata = {".tag": "file", "name": "collector.pdf"}
        with patch.object(
            dropbox_integration,
            "get_file_metadata",
            return_value=metadata,
        ), patch.object(
            dropbox_integration,
            "get_temporary_link",
            return_value="https://dropbox.test/temporary/collector.pdf",
        ) as temporary_link:
            result = dropbox_integration.file_open_details(
                "access-token",
                "/Sports Cave OS Assets/collector.pdf",
            )

        temporary_link.assert_called_once_with(
            "access-token",
            "/Sports Cave OS Assets/collector.pdf",
        )
        self.assertEqual(result["metadata"], metadata)
        self.assertEqual(
            result["temporary_link"],
            "https://dropbox.test/temporary/collector.pdf",
        )

    def test_thumbnail_uses_team_space_client_and_never_downloads_original(self):
        client = MagicMock()
        client.files_get_thumbnail.return_value = (
            SimpleNamespace(name="collector.jpg"),
            SimpleNamespace(content=b"tiny-thumbnail"),
        )
        with patch.object(
            dropbox_integration,
            "team_space_client",
            return_value=client,
        ) as rooted_client, patch.object(
            dropbox_integration,
            "get_temporary_link",
        ) as temporary_link:
            content = dropbox_integration.get_thumbnail_bytes(
                "short-lived-token",
                "/Sportscave Team Folder/collector.jpg",
                size="w64h64",
            )

        self.assertEqual(content, b"tiny-thumbnail")
        rooted_client.assert_called_once_with("short-lived-token")
        call = client.files_get_thumbnail.call_args
        self.assertEqual(call.args[0], "/Sportscave Team Folder/collector.jpg")
        self.assertIn("w64h64", repr(call.kwargs["size"]))
        self.assertIn("jpeg", repr(call.kwargs["format"]))
        temporary_link.assert_not_called()

    def test_windows_keep_both_starts_at_two_and_preserves_extension(self):
        with patch.object(
            dropbox_integration,
            "path_exists",
            side_effect=[True, False],
        ) as exists:
            result = dropbox_integration.windows_numbered_path(
                "token",
                "/Sportscave Team Folder/Images/final.jpg",
            )

        self.assertEqual(result, "/Sportscave Team Folder/Images/final (3).jpg")
        self.assertEqual(exists.call_args_list[0].args[1], "/Sportscave Team Folder/Images/final (2).jpg")

    def test_copy_and_move_use_dropbox_server_side_operations_for_files_and_folders(self):
        client = MagicMock()
        client.files_copy_v2.return_value = SimpleNamespace(
            metadata={".tag": "folder", "name": "Campaign"}
        )
        client.files_move_v2.return_value = SimpleNamespace(
            metadata={".tag": "file", "name": "final.jpg"}
        )
        root = "/Sportscave Team Folder"
        with patch.object(dropbox_integration, "team_space_client", return_value=client):
            copied = dropbox_integration.copy_path(
                "token",
                f"{root}/Source/Campaign",
                f"{root}/Destination/Campaign",
                root_path=root,
            )
            moved = dropbox_integration.move_path(
                "token",
                f"{root}/Source/final.jpg",
                f"{root}/Destination/final.jpg",
                root_path=root,
            )

        self.assertEqual(copied[".tag"], "folder")
        self.assertEqual(moved["name"], "final.jpg")
        client.files_copy_v2.assert_called_once_with(
            f"{root}/Source/Campaign",
            f"{root}/Destination/Campaign",
            autorename=False,
            allow_shared_folder=False,
        )
        client.files_move_v2.assert_called_once_with(
            f"{root}/Source/final.jpg",
            f"{root}/Destination/final.jpg",
            autorename=False,
            allow_shared_folder=False,
        )

    def test_copy_and_move_reject_root_or_outside_paths_before_dropbox(self):
        client = MagicMock()
        root = "/Sportscave Team Folder"
        with patch.object(dropbox_integration, "team_space_client", return_value=client):
            for operation in (dropbox_integration.copy_path, dropbox_integration.move_path):
                with self.subTest(operation=operation.__name__), self.assertRaises(ValueError):
                    operation(
                        "token",
                        root,
                        f"{root}/Destination/root",
                        root_path=root,
                    )
                with self.subTest(operation=operation.__name__), self.assertRaises(ValueError):
                    operation(
                        "token",
                        f"{root}/Source/file.jpg",
                        "/Outside/file.jpg",
                        root_path=root,
                    )
        client.files_copy_v2.assert_not_called()
        client.files_move_v2.assert_not_called()

    def test_replace_restores_existing_destination_when_transfer_fails(self):
        root = "/Sportscave Team Folder"
        source = f"{root}/Source/final.jpg"
        destination = f"{root}/Destination/final.jpg"
        backup = f"{destination}.sports-cave-replaced-123"
        with patch.object(dropbox_integration.time, "time_ns", return_value=123), patch.object(
            dropbox_integration,
            "move_path",
            side_effect=[{"path_display": backup}, {"path_display": destination}],
        ) as move_path, patch.object(
            dropbox_integration,
            "copy_path",
            side_effect=RuntimeError("copy failed"),
        ), patch.object(dropbox_integration, "delete_path_recoverable") as delete_backup:
            with self.assertRaisesRegex(RuntimeError, "copy failed"):
                dropbox_integration.replace_path(
                    "token",
                    source,
                    destination,
                    operation="copy",
                    root_path=root,
                )

        self.assertEqual(move_path.call_count, 2)
        self.assertEqual(move_path.call_args_list[0].args[1:3], (destination, backup))
        self.assertEqual(move_path.call_args_list[1].args[1:3], (backup, destination))
        delete_backup.assert_not_called()

    def test_file_size_formatting_is_compact(self):
        self.assertEqual(dropbox_integration.format_file_size(0), "0 B")
        self.assertEqual(dropbox_integration.format_file_size(1536), "1.5 KB")
        self.assertEqual(dropbox_integration.format_file_size(5 * 1024 * 1024), "5.0 MB")

    def test_metadata_normaliser_extracts_extension_and_actor(self):
        row = dropbox_integration.normalise_asset_metadata(
            dropbox_file_id="id:123",
            dropbox_path="/Sports Cave OS Assets/05 Mockups/mockup.PNG",
            name="mockup.PNG",
            size=42,
            asset_type="mockups",
            uploaded_by_user_name="Nathan",
            uploaded_by_user_email="nathan@sportscave.test",
        )

        self.assertEqual(row["file_extension"], "png")
        self.assertEqual(row["uploaded_by_user_name"], "Nathan")
        self.assertEqual(row["size"], 42)

    def test_dropbox_metadata_save_helper_inserts_row(self):
        fake_conn = FakeConnection()
        metadata = dropbox_integration.normalise_asset_metadata(
            dropbox_file_id="id:file",
            dropbox_path="/Sports Cave OS Assets/01 Brand Assets/logo.png",
            name="logo.png",
            size=100,
            asset_type="brand_assets",
            uploaded_by_user_name="Nathan",
            uploaded_by_user_email="nathan@sportscave.test",
        )

        with patch.object(supabase_backend, "ensure_dropbox_schema") as ensure_schema, patch.object(
            supabase_backend,
            "connect",
            return_value=fake_conn,
        ):
            saved = supabase_backend.save_dropbox_asset_metadata(metadata)

        ensure_schema.assert_called_once_with()
        self.assertTrue(fake_conn.committed)
        self.assertEqual(saved["dropbox_file_id"], "id:file")
        self.assertEqual(saved["dropbox_path"], "/Sports Cave OS Assets/01 Brand Assets/logo.png")
        self.assertEqual(saved["asset_type"], "brand_assets")

    def test_dropbox_migration_contains_asset_table(self):
        sql = (ROOT / "migrations" / "20260722_dropbox_assets.sql").read_text(encoding="utf-8")

        self.assertIn("CREATE TABLE IF NOT EXISTS dropbox_assets", sql)
        self.assertIn("dropbox_file_id TEXT", sql)
        self.assertIn("uploaded_by_user_name TEXT", sql)


if __name__ == "__main__":
    unittest.main()
