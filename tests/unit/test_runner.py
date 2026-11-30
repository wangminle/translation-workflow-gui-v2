import os
from pathlib import Path
import subprocess

import pytest

from server.config import Settings
from server.domain.errors import Forbidden, Unprocessable, WorkbenchError
from server.gateway.runner import EngineGateway, sanitize_env


def make_settings(tmp_path: Path, **kwargs) -> Settings:
    pipeline = tmp_path / "pipeline"
    src = pipeline / "3-基础设施" / "src"
    src.mkdir(parents=True, exist_ok=True)
    (src / "run.py").write_text('APP_VERSION = "V0.3.2"\n')
    (src / "manual_revision.py").write_text("")
    prod = pipeline / "7-成果输出"
    test = pipeline / "6-测试和对比"
    prod.mkdir(parents=True, exist_ok=True)
    test.mkdir(parents=True, exist_ok=True)
    managed = src.parent / ".venv" / "bin"
    managed.mkdir(parents=True, exist_ok=True)
    (managed / "python").touch()
    return Settings(repo_root=tmp_path, pipeline_root=pipeline,
                    output_roots=[prod, test], db_path=tmp_path / "db.sqlite",
                    exports_dir=tmp_path / "exports", **kwargs)


def test_sanitize_env_strips_keys_and_pipeline_vars():
    env = sanitize_env({
        "PATH": "/bin", "ANTHROPIC_API_KEY": "secret", "ANTHROPIC_BASE_URL": "x",
        "FALLBACK_API_KEY": "fallback-secret", "FALLBACK_BASE_URL": "https://fallback.invalid",
        "TEST_PRIMARY_API_KEY": "test-secret", "TEST_FALLBACK_BASE_URL": "https://test.invalid",
        "TRANSLATION_BOOK": "demo", "TRANSLATION_LEDGER_DIR": "/tmp/l",
        "WORKBENCH_DB": "x", "HOME": "/home/u",
    })
    assert env["PATH"] == "/bin" and env["HOME"] == "/home/u"
    assert not any(k.startswith(("ANTHROPIC_", "TRANSLATION_", "WORKBENCH_",
                                 "FALLBACK_", "TEST_PRIMARY_", "TEST_FALLBACK_"))
                   for k in env)
    assert not {"secret", "fallback-secret", "test-secret"}.intersection(env.values())


def test_output_root_guards(tmp_path):
    settings = make_settings(tmp_path)
    gateway = EngineGateway(settings)
    prod = settings.output_roots[0]
    inside = prod / "20260101-批次"
    inside.mkdir(parents=True)
    path, mode = gateway.validate_output_root(inside, mode="production")
    assert path == inside.resolve() and mode == "production"

    with pytest.raises(Forbidden):
        gateway.validate_output_root(inside, mode="test")

    with pytest.raises(Forbidden):
        gateway.validate_output_root(prod)

    outside = tmp_path / "outside"
    outside.mkdir()
    with pytest.raises(Forbidden):
        gateway.validate_output_root(outside)

    archived = prod / "20260102-归档"
    archived.mkdir()
    (archived / "SHA256SUMS.txt").write_text("x")
    with pytest.raises(Forbidden) as exc:
        gateway.validate_output_root(archived, mode="production")
    assert "归档" in str(exc.value)


def test_manual_argv_is_whitelisted_and_never_shell(tmp_path):
    settings = make_settings(tmp_path)
    gateway = EngineGateway(settings)
    root = settings.output_roots[1] / "batch"
    root.mkdir()
    argv = gateway.manual_argv("prepare", volume="卷一", unit="章一", candidate="A",
                               output_root=root, manifest=tmp_path / "m.json")
    assert argv[:3] == [str(settings.pipeline_python), "src/manual_revision.py", "prepare"]
    assert "--volume" in argv and "--chapter" in argv
    assert argv.count("--output-root") == 1

    refresh = gateway.manual_argv("refresh", volume="卷一", unit="章一", candidate="A",
                                  output_root=root)
    assert "--chapter" not in refresh, "refresh 不接受 --chapter"

    with pytest.raises(ValueError):
        gateway.manual_argv("rm", volume="卷一", unit="章一", candidate="",
                            output_root=root)
    with pytest.raises(Forbidden):
        gateway.manual_argv("prepare", volume="卷一", unit="-rf", candidate="",
                            output_root=root, manifest=tmp_path / "m.json")


def test_version_mismatch_forces_readonly(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    gateway = EngineGateway(settings)
    monkeypatch.setattr(EngineGateway, "bridge",
                        lambda self, op, payload, **kw: {"version": "V0.3.1",
                                                         "modules": {}, "errors": []})
    status = gateway.doctor(force=True)
    assert status.available and status.readonly
    assert "V0.3.1" in status.reason
    with pytest.raises(WorkbenchError):
        gateway.ensure_write()


def test_batch_date_and_env(tmp_path):
    settings = make_settings(tmp_path)
    gateway = EngineGateway(settings)
    root = settings.output_roots[1] / "20261120-批次"
    root.mkdir()
    env = gateway.build_env(book_slug="demo", output_root=root, mode="test")
    assert env["TRANSLATION_BOOK"] == "demo"
    assert env["TRANSLATION_LEDGER_DIR"] == str(root / ".ledger")
    assert env["KUAILE_BATCH_DATE"] == "20261120"
    assert gateway.batch_date(root) == "20261120"


def test_manual_uses_validated_absolute_output_root(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    gateway = EngineGateway(settings)
    root = settings.output_roots[1] / "20261120-批次"
    root.mkdir()
    monkeypatch.chdir(tmp_path)
    captured = {}

    class Completed:
        returncode = 0
        stdout = "ok"
        stderr = ""

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        return Completed()

    monkeypatch.setattr(subprocess, "run", fake_run)
    relative = root.relative_to(tmp_path)
    result = gateway.run_manual("refresh", book_slug="demo", volume="", unit="章一",
                                candidate="", output_root=relative, mode="test",
                                volume_mode=False)
    assert result.ok
    assert captured["argv"][captured["argv"].index("--output-root") + 1] == str(root.resolve())


def test_host_python_fallback_is_readonly(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    (settings.infra_dir / ".venv" / "bin" / "python").unlink()
    gateway = EngineGateway(settings)
    modules = {name: "ok" for name in (
        "book_config", "review_pipeline", "paragraph_alignment",
        "sentence_alignment", "translate_pipeline", "manual_revision",
    )}
    monkeypatch.setattr(EngineGateway, "bridge",
                        lambda self, op, payload, **kw: {
                            "version": settings.pipeline_version, "modules": modules,
                            "errors": [],
                        })
    status = gateway.doctor(force=True)
    assert status.readonly and "宿主 Python" in status.reason
