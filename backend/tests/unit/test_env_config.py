"""配置只用临时目录和虚构值验证，不读取开发机凭据或连接服务。"""
import os
from pathlib import Path

import pytest
import yaml
from dotenv import dotenv_values

from ai_ops import paths
from ai_ops.config import load_config


@pytest.fixture
def root(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("AIOPS_"):
            monkeypatch.delenv(key)
    monkeypatch.setattr(paths, "REPO_ROOT", tmp_path)
    (tmp_path / "config").mkdir()
    return tmp_path


def test_local_precedence_and_literal_password(root, monkeypatch):
    (root / "config/llm.yaml").write_text("enabled: true\nmodel: old\ntimeout: 18\n")
    (root / ".env").write_text(
        "AIOPS_LLM_ENABLED=false\nAIOPS_LLM_MODEL=local\nAIOPS_LLM_TIMEOUT=\n"
        "AIOPS_LLM_API_KEY='a${TEST}#b'\n", encoding="utf-8-sig")
    monkeypatch.setenv("AIOPS_LLM_MODEL", "process")
    monkeypatch.setenv("AIOPS_LLM_ENABLED", "")
    assert load_config("llm") == dict(enabled=False, model="process", timeout=18,
                                      api_key="a${TEST}#b")
    assert "AIOPS_LLM_API_KEY" not in os.environ
    monkeypatch.delenv("AIOPS_LLM_MODEL")
    assert load_config("llm")["model"] == "local"


def test_isolated_config_ignores_local_secrets(root, monkeypatch):
    (root / ".env").write_text("AIOPS_LLM_API_KEY=local")
    monkeypatch.setenv("AIOPS_CONFIG_DIR", str(root / "config"))
    monkeypatch.setenv("AIOPS_LLM_TIMEOUT", "10")
    assert load_config("llm") == {"timeout": 10}
    monkeypatch.delenv("AIOPS_CONFIG_DIR")
    monkeypatch.setattr(paths, "REPO_ROOT", None)
    assert load_config("mysql") == {}


def test_mysql_never_inherits_gauss_or_yaml(root, monkeypatch):
    (root / "config/mysql.yaml").write_text("host: ignored\nuser: ignored\npassword: ignored")
    (root / ".env").write_text("AIOPS_DB_PASSWORD=legacy\nAIOPS_MYSQL_HOST=sample\n")
    assert load_config("db") == {"password": "legacy"}
    assert load_config("mysql") == {}
    with pytest.raises(ValueError, match="AIOPS_MYSQL_USER.*AIOPS_MYSQL_PASSWORD"):
        load_config("mysql", required=True)
    monkeypatch.setenv("AIOPS_MYSQL_USER", "app")
    monkeypatch.setenv("AIOPS_MYSQL_PASSWORD", "fake")
    assert load_config("mysql", required=True) == dict(
        host="sample", port=3306, user="app", password="fake", database="error_kb")


@pytest.mark.parametrize("name,key,value", [
    ("mysql", "DATABASE", "wrong_schema"), ("mysql", "PORT", "65536"),
    ("mysql", "PORT", "0"), ("mysql", "PORT", "bad_port"),
    ("llm", "ENABLED", "bad_flag"), ("llm", "TIMEOUT", "bad_timeout"),
])
def test_invalid_override_reports_only_field(root, monkeypatch, name, key, value):
    variable = f"AIOPS_{name.upper()}_{key}"
    monkeypatch.setenv(variable, value)
    with pytest.raises(ValueError, match=variable) as exc:
        load_config(name)
    assert value not in str(exc.value)


@pytest.mark.parametrize("name,section,items", [
    ("iquant_preopen", "ssh_defaults", "channels"),
    ("iquant_probe", "defaults", "targets"), ("iquant_log", "defaults", "targets"),
])
def test_shared_ssh_is_opt_in_and_requires_both_fields(root, monkeypatch, name, section, items):
    path = root / f"config/{name}.yaml"
    path.write_text(f"{section}: {{credential_ref: IQUANT_TEST_SSH}}\n{items}: [{{host: test}}]")
    monkeypatch.setenv("AIOPS_IQUANT_TEST_SSH_USER", "ops")
    with pytest.raises(ValueError, match="AIOPS_IQUANT_TEST_SSH_PASSWORD"):
        load_config(name)
    monkeypatch.setenv("AIOPS_IQUANT_TEST_SSH_PASSWORD", "fake")
    assert load_config(name)[section] == {"username": "ops", "password": "fake"}
    path.write_text(f"{section}: {{username: legacy}}")
    assert load_config(name)[section] == {"username": "legacy"}


@pytest.mark.parametrize("body", [
    "defaults: {credential_ref: OTHER}",
    "defaults: {credential_ref: IQUANT_TEST_SSH, username: legacy}",
    "defaults: {credential_ref: IQUANT_TEST_SSH}\ntargets: [{password: other}]",
])
def test_reject_unknown_or_mixed_credentials(root, body):
    (root / "config/iquant_probe.yaml").write_text(body)
    with pytest.raises(ValueError, match="SSH|credential_ref"):
        load_config("iquant_probe")


def test_log_credentials_reach_single_and_multiple_targets(root, monkeypatch):
    from ai_ops.iquant.log_collector import normalize_targets

    monkeypatch.setenv("AIOPS_IQUANT_TEST_SSH_USER", "ops")
    monkeypatch.setenv("AIOPS_IQUANT_TEST_SSH_PASSWORD", "fake")
    path = root / "config/iquant_log.yaml"
    path.write_text("credential_ref: IQUANT_TEST_SSH\nhost: one\nfiles: [a.log]")
    assert normalize_targets(load_config("iquant_log"))[0]["username"] == "ops"
    path.write_text("defaults: {credential_ref: IQUANT_TEST_SSH}\n"
                    "targets: [{host: one}, {host: two}]")
    targets = normalize_targets(load_config("iquant_log"))
    assert [t["password"] for t in targets] == ["fake", "fake"]


def test_kb_root_is_independent_of_working_directory(root, monkeypatch):
    from ai_ops.kb.client import KnowledgeClient

    (root / "config/kb.yaml").write_text("kb_root: var/kb/dimple")
    monkeypatch.chdir(root / "config")
    assert Path(KnowledgeClient().kb_root) == root / "var/kb/dimple"
    custom = root / "another-package"
    monkeypatch.setenv("AIOPS_KB_ROOT", str(custom))
    assert Path(KnowledgeClient().kb_root) == custom
    assert paths.knowledge_root("") == ""
    monkeypatch.setattr(paths, "REPO_ROOT", None)
    assert Path(paths.knowledge_root("var/kb/dimple")) == Path("/app/var/kb/dimple")


def test_compose_forwards_template_only_to_backend():
    repo = Path(__file__).resolve().parents[3]
    template = dotenv_values(repo / ".env.example", interpolate=False)
    services = yaml.safe_load((repo / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    assert services["aiops"]["environment"] == {key: "${" + key + ":-}" for key in template}
    assert "environment" not in services["nginx"]
    assert "env_file" not in services["nginx"]
    assert "./var/kb/dimple:/app/var/kb/dimple:ro" in services["aiops"]["volumes"]
    assert not any("var/kb" in path for path in services["nginx"]["volumes"])


def test_doctor_redacts_model_and_database_details(root, monkeypatch, capsys):
    from ai_ops.engine import db
    from ai_ops.ops import doctor

    def unavailable(_sql):
        raise OSError("private-connection-string")

    monkeypatch.setattr(db, "query", unavailable)
    monkeypatch.setenv("AIOPS_LLM_API_KEY", "private-key")
    monkeypatch.setenv("AIOPS_LLM_BASE_URL", "private-endpoint")
    doctor.main()
    output = capsys.readouterr().out
    assert "有密钥=True" in output
    assert "OSError" in output
    assert "private-" not in output
