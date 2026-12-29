from nexus.security import workspace_file


def test_deliverables_outside_the_workspace_do_not_count(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (tmp_path / "secret").write_text("x")
    (ws / "a.md").write_text("x")
    (ws / "link").symlink_to(tmp_path / "secret")
    assert workspace_file(ws, "a.md")
    for bad in ("../secret", str(tmp_path / "secret"), "link", "missing", ""):
        assert workspace_file(ws, bad) is None
