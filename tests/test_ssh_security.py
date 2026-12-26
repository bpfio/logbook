import pytest
import asyncssh

from logbook import ssh_server


def test_password_authentication_is_permanently_disabled(monkeypatch):
    monkeypatch.setenv("SSH_ENABLE_PASSWORD_AUTH", "1")
    monkeypatch.setenv("SSH_PASSWORD", "a-strong-test-password-2026")
    assert ssh_server.password_auth_enabled() is False
    assert ssh_server.LogbookSSHServer().password_auth_supported() is False


def test_startup_requires_public_key_even_if_legacy_password_env_is_set(monkeypatch, tmp_path):
    monkeypatch.setenv("SSH_ENABLE_PASSWORD_AUTH", "1")
    monkeypatch.setenv("SSH_PASSWORD", "a-strong-test-password-2026")
    monkeypatch.setattr(ssh_server, "AUTHORIZED_KEYS_PATH", str(tmp_path / "missing"))
    monkeypatch.setattr(ssh_server, "AGENT_KEYS_ROOT", tmp_path / "agent_keys")
    monkeypatch.delenv("SSH_AUTHORIZED_KEYS", raising=False)
    with pytest.raises(RuntimeError, match="no valid authorized public key"):
        ssh_server.validate_ssh_authentication()


@pytest.mark.asyncio
async def test_configured_and_wrong_passwords_are_both_rejected(monkeypatch):
    monkeypatch.setenv("SSH_ENABLE_PASSWORD_AUTH", "1")
    monkeypatch.setenv("SSH_PASSWORD", "a-strong-test-password-2026")
    server = ssh_server.LogbookSSHServer()
    assert await server.validate_password("sysadmin", "a-strong-test-password-2026") is False
    assert await server.validate_password("sysadmin", "logbook") is False


def test_startup_accepts_configured_public_key(monkeypatch, tmp_path):
    key = asyncssh.generate_private_key("ssh-ed25519")
    public_key = key.export_public_key().decode("ascii").strip()
    monkeypatch.setattr(ssh_server, "AUTHORIZED_KEYS_PATH", str(tmp_path / "missing"))
    monkeypatch.setattr(ssh_server, "AGENT_KEYS_ROOT", tmp_path / "agent_keys")
    monkeypatch.setenv("SSH_AUTHORIZED_KEYS", public_key)
    ssh_server.validate_ssh_authentication()


def test_ssh_principal_resolves_to_trusted_agent_identity(monkeypatch):
    monkeypatch.setenv("LOGBOOK_DEFAULT_AGENT_ID", "agy")
    assert ssh_server.resolve_agent_identity("sysadmin") == "agy"
    assert ssh_server.resolve_agent_identity("zcode") == "zcode"
    with pytest.raises(RuntimeError, match="invalid SSH agent identity"):
        ssh_server.resolve_agent_identity("../escape")
