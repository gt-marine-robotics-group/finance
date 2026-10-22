"""Purchase --fresh must reach order preparation without a bulk evidence download."""

import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock

import openpyxl
import pandas as pd
import pytest

from mrg_finance import automation, cli, evidence_sync


@pytest.mark.parametrize("command", ["purchase", "bill-request"])
def test_request_fresh_refreshes_workbook_then_defers_evidence_until_selection(monkeypatch, tmp_path, command):
    workbook = tmp_path / "FY27_Bills_Budget.xlsx"
    monkeypatch.setattr(cli, "get_xlsx_path", lambda: str(workbook))
    argv = ["mrg-finance", command, "--fresh"]
    if command == "purchase":
        argv += ["--order", "test-order"]
    monkeypatch.setattr(cli.sys, "argv", argv)
    copies = []
    def rclone(command, **kwargs):
        copies.append(command)
        if command[-2].endswith("/screenshots"):
            raise subprocess.TimeoutExpired(command, 60)  # Reproduce the reported failure.
        assert command[-2].endswith("FY27_Bills_Budget.xlsx")
        assert command[-1] == str(tmp_path)
        assert kwargs["timeout"] == 30
        return subprocess.CompletedProcess(command, 0, "", "")
    monkeypatch.setattr(cli.subprocess, "run", rclone)
    prepare = MagicMock()
    monkeypatch.setattr(cli, "cmd_purchase" if command == "purchase" else "cmd_bill_request", prepare)
    cli.main()
    assert len(copies) == 1
    prepare.assert_called_once()
    if command == "purchase":
        assert prepare.call_args.args[0].order == "test-order"


def test_default_archive_sync_remains_available_to_other_commands(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "get_xlsx_path", lambda: str(tmp_path / "budget.xlsx"))
    monkeypatch.setattr(cli, "SCREENSHOT_DIR", str(tmp_path / "screenshots"))
    run = MagicMock(return_value=subprocess.CompletedProcess([], 0, "", ""))
    monkeypatch.setattr(cli.subprocess, "run", run)
    cli.fresh_sync()
    assert run.call_count == 2
    screenshot_copy = run.call_args_list[1].args[0]
    assert screenshot_copy[-2].endswith("/screenshots")
    assert screenshot_copy[-1] == str(tmp_path / "screenshots")


def test_purchase_downloads_only_selected_order_before_starting_preparation(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "SCREENSHOT_DIR", str(tmp_path / "screenshots"))
    monkeypatch.setattr(cli, "load_ordering", lambda: pd.DataFrame([
        {"Order ID": "selected", "Bill Item ID": "1", "Quantity": 1, "Status": "Pending"},
        {"Order ID": "other", "Bill Item ID": "2", "Quantity": 1, "Status": "Pending"},
    ]))
    monkeypatch.setattr(cli, "load_xlsx", lambda: pd.DataFrame([
        {"Bill Item ID": "1", "Item Name": "Part", "Cost": 10, "Vendor": "Amazon"}]))
    download = MagicMock()
    monkeypatch.setattr(evidence_sync, "download_evidence_folder", download)
    def launch(command):
        download.assert_called_once_with(str(tmp_path / "screenshots/selected"))
        assert command[command.index("--order") + 1] == "selected"
        assert "--fresh" not in command  # Do not repeat the workbook sync in the child.
        return subprocess.CompletedProcess(command, 0)
    monkeypatch.setattr(cli.subprocess, "run", launch)
    with pytest.raises(SystemExit) as result:
        cli.cmd_purchase(SimpleNamespace(order="selected", fresh=True, cart_source="automated"))
    assert result.value.code == 0


def test_bill_wrapper_defers_evidence_sync_to_selected_bill_without_resyncing_workbook(monkeypatch):
    run = MagicMock(return_value=subprocess.CompletedProcess([], 0))
    monkeypatch.setattr(cli.subprocess, "run", run)
    with pytest.raises(SystemExit):
        cli.cmd_bill_request(SimpleNamespace(bill="Flight Bill", fresh=True))
    command = run.call_args.args[0]
    assert "--sync-evidence" in command
    assert "--fresh" not in command


def test_bill_downloads_its_sanitized_folder_after_selection_before_login(monkeypatch, tmp_path):
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Bills"
    sheet.append(["Bill Item ID", "Bill No.", "Bill Title", "Item Name", "Cost", "Quantity", "Link"])
    sheet.append(["1", "344042", "Flight / Travel Bill", "Flights", 1000, 1, ""])
    path = tmp_path / "budget.xlsx"
    workbook.save(path)
    workbook.close()
    monkeypatch.setattr(automation.sys, "argv", ["automation.py", "--excel-path", str(path),
                                               "--bill", "Flight / Travel Bill", "--sync-evidence"])
    monkeypatch.setattr(automation, "SCREENSHOT_DIR", str(tmp_path / "screenshots"))
    monkeypatch.setattr(automation, "USERNAME", "")
    monkeypatch.setattr(automation, "BILL_NO", "")
    download = MagicMock()
    monkeypatch.setattr(evidence_sync, "download_evidence_folder", download)
    class BeforeLogin(Exception):
        pass
    def stop(prompt):
        assert "GT username" in prompt
        download.assert_called_once_with(str(tmp_path / "screenshots/Flight _ Travel Bill"))
        raise BeforeLogin
    monkeypatch.setattr("builtins.input", stop)
    with pytest.raises(BeforeLogin):
        automation.main()


@pytest.mark.parametrize("failure", [subprocess.TimeoutExpired("rclone", 60), FileNotFoundError("rclone missing")])
def test_selected_evidence_sync_failure_preserves_local_files_and_does_not_crash(monkeypatch, tmp_path, capsys, failure):
    folder = tmp_path / "selected-order"
    folder.mkdir()
    image = folder / "checked.png"
    image.write_bytes(b"local evidence")
    run = MagicMock(side_effect=failure)
    monkeypatch.setattr(evidence_sync.subprocess, "run", run)
    assert evidence_sync.download_evidence_folder(folder) is False
    assert image.read_bytes() == b"local evidence"
    assert run.call_args.args[0][-2].endswith("/screenshots/selected-order")
    assert "Continuing with local files" in capsys.readouterr().out


def test_evidence_download_targets_one_folder_and_reports_success(monkeypatch, tmp_path):
    run = MagicMock(return_value=subprocess.CompletedProcess([], 0, "", ""))
    monkeypatch.setattr(evidence_sync.subprocess, "run", run)
    folder = tmp_path / "Flight Bill"
    assert evidence_sync.download_evidence_folder(folder)
    assert run.call_args.args[0][-2:] == [
        "onedrive:OPS-1 Operations/FY27 Finances/screenshots/Flight Bill", str(folder)]
