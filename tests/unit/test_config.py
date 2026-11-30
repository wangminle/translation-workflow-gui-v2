from pathlib import Path

from server.config import load_settings


def _write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "workbench.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_pipeline_python_override_and_readonly(tmp_path):
    python = tmp_path / "python"
    python.write_text("", encoding="utf-8")
    logs = tmp_path / "data" / "logs"
    cfg = _write(tmp_path, f"""
pipeline_root = "{tmp_path / 'pipeline'}"
pipeline_python = "{python}"
allow_write = false
logs_dir = "{logs}"
""")
    settings = load_settings(cfg)
    assert settings.pipeline_python == python.resolve()
    assert settings.pipeline_python_is_fallback is False
    assert settings.allow_write is False
    assert settings.logs_dir == logs.resolve()


def test_missing_pipeline_python_override_is_fallback(tmp_path):
    cfg = _write(tmp_path, f"""
pipeline_root = "{tmp_path / 'pipeline'}"
pipeline_python = "{tmp_path / 'missing-python'}"
""")
    settings = load_settings(cfg)
    assert settings.pipeline_python == (tmp_path / "missing-python").resolve()
    assert settings.pipeline_python_is_fallback is True


def test_pipeline_python_env_overrides_toml(tmp_path, monkeypatch):
    cfg = _write(tmp_path, f'pipeline_root = "{tmp_path / "pipeline"}"\n')
    env_python = tmp_path / "env-python"
    env_python.write_text("", encoding="utf-8")
    monkeypatch.setenv("WORKBENCH_PIPELINE_PYTHON", str(env_python))
    settings = load_settings(cfg)
    assert settings.pipeline_python == env_python.resolve()
    assert settings.pipeline_python_is_fallback is False

def test_runtime_dir_relocates_runtime_data(tmp_path):
    runtime = tmp_path / "alt-runtime"
    explicit_db = tmp_path / "elsewhere" / "wb.db"
    cfg = _write(tmp_path, f"""
pipeline_root = "{tmp_path / 'pipeline'}"
runtime_dir = "{runtime}"
db_path = "{explicit_db}"
""")
    settings = load_settings(cfg)
    assert settings.runtime_dir == runtime.resolve()
    # 没显式写出的运行数据路径跟着运行数据根走；显式写出的仍然优先。
    assert settings.exports_dir == runtime.resolve() / "exports"
    assert settings.backup_dir == runtime.resolve() / "backups"
    assert settings.logs_dir == runtime.resolve() / "logs"
    assert settings.db_path == explicit_db.resolve()


def test_runtime_dir_defaults_to_repo_runtime(tmp_path):
    cfg = _write(tmp_path, f'pipeline_root = "{tmp_path / "pipeline"}"\n')
    settings = load_settings(cfg)
    assert settings.runtime_dir == settings.repo_root / "runtime"
    assert settings.db_path == settings.repo_root / "runtime" / "workbench.db"
    assert settings.audit_dir == settings.repo_root / "runtime" / "audit"
    # WBS 3.8：生产写入默认关闭，必须显式配置才打开。
    assert settings.allow_production_write is False


def test_production_write_switch_and_audit_dir(tmp_path, monkeypatch):
    audit = tmp_path / "audit-log"
    cfg = _write(tmp_path, f"""
pipeline_root = "{tmp_path / 'pipeline'}"
allow_production_write = true
audit_dir = "{audit}"
""")
    settings = load_settings(cfg)
    assert settings.allow_production_write is True
    assert settings.audit_dir == audit.resolve()

    monkeypatch.setenv("WORKBENCH_ALLOW_PRODUCTION_WRITE", "0")
    monkeypatch.setenv("WORKBENCH_AUDIT_DIR", str(tmp_path / "env-audit"))
    settings = load_settings(cfg)
    assert settings.allow_production_write is False
    assert settings.audit_dir == (tmp_path / "env-audit").resolve()
