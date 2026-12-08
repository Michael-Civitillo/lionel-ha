"""Tests for the command line tool in scripts/lionchief_cli.py.

The tool loads its own copy of the protocol package (``lionchief_ble``), so
the fake Bluetooth layer is patched into that copy.
"""

from __future__ import annotations

from collections.abc import Generator
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
from types import ModuleType
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.lionchief.lionchief_ble.models import SoundChannel
from custom_components.lionchief.lionchief_ble.protocol import (
    sound_pitch_frame,
    speed_frame,
)
from tests import ADDRESS, NAME
from tests.bluetooth import generate_ble_device
from tests.fake_ble import DEFAULT_ANSWERS, FakeConnector

ROOT = Path(__file__).resolve().parent.parent
CLI_PATH = ROOT / "scripts" / "lionchief_cli.py"
INTEGRATION_DIR = ROOT / "custom_components" / "lionchief"


@pytest.fixture(scope="module")
def cli() -> ModuleType:
    """Load the tool as a module."""
    spec = importlib.util.spec_from_file_location("lionchief_cli", CLI_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def cli_connector(cli: ModuleType) -> Generator[FakeConnector]:
    """Replace establish_connection in the tool's copy of the client."""
    fake = FakeConnector()
    with patch.object(sys.modules["lionchief_ble.client"], "establish_connection", new=fake):
        yield fake


def test_tool_does_not_need_home_assistant() -> None:
    code = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('cli', {str(CLI_PATH)!r})\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "print(sorted({name.split('.')[0] for name in sys.modules} & {'homeassistant'}))\n"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "[]"


def test_integration_folder_is_not_left_on_the_path(cli: ModuleType) -> None:
    """The folder holds select.py, which would shadow the standard library module."""
    assert str(INTEGRATION_DIR) not in sys.path


def test_parser(cli: ModuleType) -> None:
    args = cli.build_parser().parse_args(
        [
            "--checksum",
            "ones_complement",
            "--write-mode",
            "without_response",
            "pitch",
            "LC-1",
            "speech",
            "-1",
        ]
    )
    assert args.checksum == "ones_complement"
    assert args.write_mode == "without_response"
    assert (args.command, args.device, args.channel, args.value) == ("pitch", "LC-1", "speech", -1)
    defaults = cli.build_parser().parse_args(["status", "LC-1"])
    assert (defaults.checksum, defaults.write_mode) == ("standard", "auto")


async def test_drive_loop(cli: ModuleType, cli_connector: FakeConnector) -> None:
    session = cli.Session(generate_ble_device(ADDRESS, NAME), None, checksum="none")
    reader = cli.LineReader(io.StringIO("s 5\nbogus\np speech -1\nx\nq\nnever read\n"))
    await cli.drive_loop(session.client, reader)
    await session.close()
    # "none" leaves the checksum byte off every frame.
    assert cli_connector.client.writes[:3] == [
        speed_frame(5)[:-1],
        sound_pitch_frame(SoundChannel.SPEECH, -1)[:-1],
        speed_frame(0)[:-1],
    ]


async def test_drive_loop_ends_with_the_input(
    cli: ModuleType, cli_connector: FakeConnector
) -> None:
    session = cli.Session(generate_ble_device(ADDRESS, NAME), None)
    await cli.drive_loop(session.client, cli.LineReader(io.StringIO("s 3\n")))
    await session.close()
    assert cli_connector.client.writes[0] == speed_frame(3)


async def test_status_command(
    cli: ModuleType, cli_connector: FakeConnector, capsys: pytest.CaptureFixture[str]
) -> None:
    cli_connector.client_kwargs["answers"] = DEFAULT_ANSWERS
    args = cli.build_parser().parse_args(["status", ADDRESS])
    args.dump_file = None
    device = generate_ble_device(ADDRESS, NAME)
    with patch.object(cli, "find_device", AsyncMock(return_value=device)):
        await cli.cmd_status(args)
    out = capsys.readouterr().out
    assert "Reported speed 0, reverse, headlight on, bell off" in out
    assert "Horn    volume 14, pitch -2" in out
    assert "Engine  volume 6, pitch 0" in out


async def test_status_without_answers(
    cli: ModuleType, cli_connector: FakeConnector, capsys: pytest.CaptureFixture[str]
) -> None:
    args = cli.build_parser().parse_args(["status", ADDRESS])
    args.dump_file = None
    device = generate_ble_device(ADDRESS, NAME)
    with (
        patch.object(cli, "STATUS_WAIT", 0.01),
        patch.object(cli, "find_device", AsyncMock(return_value=device)),
    ):
        await cli.cmd_status(args)
    out = capsys.readouterr().out
    assert "No status answer" in out
    assert "No sound settings answer." in out
