"""Config portability: platform-neutral MCP config with ${VAR} expansion."""

import json

import main


def test_load_mcp_config_expands_env_and_has_no_absolute_paths(monkeypatch):
    monkeypatch.delenv("CLI_AGENT_PROJECTS_DIR", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    servers = main.load_mcp_config()

    assert servers["everything"]["command"] == "npx"
    assert servers["filesystem"]["args"][-1] == str(main.ROOT.parent)
    assert servers["github-remote"]["headers"]["Authorization"] == "Bearer test-token"

    # No machine-specific absolute path should be baked into the shipped config.
    raw = json.loads(main.MCP_CONFIG.read_text(encoding="utf-8"))
    assert "C:" not in json.dumps(raw)
    assert "PRIYANKA" not in json.dumps(raw)


def test_load_mcp_config_honours_projects_dir_override(monkeypatch):
    monkeypatch.setenv("CLI_AGENT_PROJECTS_DIR", "/custom/projects")
    servers = main.load_mcp_config()
    assert "/custom/projects" in servers["filesystem"]["args"]
