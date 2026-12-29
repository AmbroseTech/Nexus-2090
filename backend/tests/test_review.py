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


async def test_demo_button_never_opens_an_admin_session(client, db, app):
    async with db.session() as s:
        email = app.state.services.settings.demo_email
        await s.execute(update(User).where(User.email == email).values(role=Role.ADMIN))
        await s.commit()
    async with client() as c:
        assert (await c.post("/api/auth/demo")).status_code == 403
