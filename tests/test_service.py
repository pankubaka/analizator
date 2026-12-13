import plistlib
import subprocess

from studio import service


class FakeLaunchctl:
    def __init__(self, stdout=""):
        self.calls = []
        self.stdout = stdout

    def __call__(self, args, **kwargs):
        self.calls.append(args)
        return subprocess.CompletedProcess(args, 0, stdout=self.stdout, stderr="")


def test_install_writes_launch_agent_and_loads_it(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "analizator"
    project.mkdir()
    run = FakeLaunchctl()
    target = service.install(project, 8765, run=run, home=home)

    assert target == home / "Library/LaunchAgents/pl.pankubaka.studio.plist"
    data = plistlib.loads(target.read_bytes())
    assert data["ProgramArguments"][1:] == ["-m", "studio", "serve", "--share", "--port", "8765"]
    assert data["WorkingDirectory"] == str(project.resolve())
    assert data["RunAtLoad"] and data["KeepAlive"]
    assert f"{home}/.local/bin" in data["EnvironmentVariables"]["PATH"]
    assert data["StandardOutPath"].endswith("Library/Logs/studio.log")
    assert [c[1] for c in run.calls] == ["bootout", "bootstrap"]


def test_uninstall_and_status(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "p"
    project.mkdir()
    service.install(project, 8765, run=FakeLaunchctl(), home=home)
    assert service.uninstall(run=FakeLaunchctl(), home=home)
    assert not service.plist_path(home).exists()
    assert not service.uninstall(run=FakeLaunchctl(), home=home)

    assert service.is_running(run=FakeLaunchctl(stdout="\tstate = running\n"))
    assert not service.is_running(run=FakeLaunchctl(stdout="state = not running"))
