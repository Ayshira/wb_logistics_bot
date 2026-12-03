from unittest.mock import Mock

import pytest

from src import wb_session_experiment as experiment


def test_find_edge_uses_standard_windows_location(tmp_path, monkeypatch):
    edge = tmp_path / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    edge.parent.mkdir(parents=True)
    edge.touch()
    monkeypatch.setenv("PROGRAMFILES(X86)", str(tmp_path))
    assert experiment.find_edge() == edge


@pytest.mark.parametrize(
    "args, profile_name, url",
    [([], "profile", "https://www.wildberries.ru/"),
     (["--seller"], "seller-profile", "https://seller.wildberries.ru/")],
)
def test_launch_uses_separate_profile_and_official_site(monkeypatch, tmp_path, args, profile_name, url):
    monkeypatch.setattr(experiment.sys, "platform", "win32")
    monkeypatch.setattr(experiment.sys, "argv", ["wb_session_experiment", *args])
    monkeypatch.setattr(experiment, "find_edge", lambda: tmp_path / "msedge.exe")
    monkeypatch.setattr(experiment, "PROFILE", tmp_path / "profile")
    monkeypatch.setattr(experiment, "SELLER_PROFILE", tmp_path / "seller-profile")
    process = Mock()
    popen = Mock(return_value=process)
    monkeypatch.setattr(experiment.subprocess, "Popen", popen)

    assert experiment.main() == 0
    popen.assert_called_once_with(
        [str(tmp_path / "msedge.exe"), f"--user-data-dir={tmp_path / profile_name}",
         "--new-window", url],
        shell=False,
    )
    process.wait.assert_called_once()


def test_missing_browser_is_reported(monkeypatch):
    monkeypatch.setattr(experiment.sys, "platform", "win32")
    monkeypatch.setattr(experiment, "find_edge", Mock(side_effect=FileNotFoundError("not found")))
    assert experiment.main() == 1


def test_unknown_argument_is_rejected(monkeypatch):
    monkeypatch.setattr(experiment.sys, "platform", "win32")
    monkeypatch.setattr(experiment.sys, "argv", ["wb_session_experiment", "--other"])
    assert experiment.main() == 1