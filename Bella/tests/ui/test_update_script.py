import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "bella-update.sh"


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "user.email=t@example.com", "-c", "user.name=t", *args],
        cwd=cwd, capture_output=True, text=True,
    )


def _origin(tmp_path: Path) -> Path:
    origin = tmp_path / "origin"
    git(tmp_path, "init", "--bare", "-q", str(origin))
    git(origin, "symbolic-ref", "HEAD", "refs/heads/main")
    return origin


def _seed(origin: Path, tmp_path: Path) -> Path:
    work = tmp_path / "seed"
    git(tmp_path, "clone", "-q", str(origin), str(work))
    (work / "app.txt").write_text("one\n")
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "one")
    git(work, "push", "-q", "origin", "HEAD:main")
    return work


def _clone(origin: Path, tmp_path: Path) -> Path:
    app = tmp_path / "app"
    git(tmp_path, "clone", "-q", str(origin), str(app))
    return app


def _update(app: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(SCRIPT), str(app)], capture_output=True, text=True,
    )


def test_fast_forwards_to_origin(tmp_path):
    origin = _origin(tmp_path)
    work = _seed(origin, tmp_path)
    app = _clone(origin, tmp_path)

    (work / "app.txt").write_text("two\n")
    git(work, "commit", "-q", "-am", "two")
    git(work, "push", "-q", "origin", "HEAD:main")

    done = _update(app)
    assert done.returncode == 0, done.stderr
    assert (app / "app.txt").read_text() == "two\n"
    assert "Updated to" in done.stdout


def test_already_up_to_date(tmp_path):
    origin = _origin(tmp_path)
    _seed(origin, tmp_path)
    app = _clone(origin, tmp_path)

    done = _update(app)
    assert done.returncode == 0, done.stderr
    assert "Already up to date" in done.stdout


def test_refuses_when_diverged(tmp_path):
    origin = _origin(tmp_path)
    work = _seed(origin, tmp_path)
    app = _clone(origin, tmp_path)

    (app / "local.txt").write_text("local\n")
    git(app, "add", "-A")
    git(app, "commit", "-q", "-m", "local work")
    before = git(app, "rev-parse", "HEAD").stdout.strip()

    (work / "app.txt").write_text("remote\n")
    git(work, "commit", "-q", "-am", "remote")
    git(work, "push", "-q", "origin", "HEAD:main")

    done = _update(app)
    assert done.returncode == 1
    assert "refused" in done.stderr.lower()
    assert git(app, "rev-parse", "HEAD").stdout.strip() == before
    assert (app / "local.txt").read_text() == "local\n"


def test_refuses_when_local_edits_block_the_update(tmp_path):
    origin = _origin(tmp_path)
    work = _seed(origin, tmp_path)
    app = _clone(origin, tmp_path)

    (app / "app.txt").write_text("local edit\n")  # uncommitted

    (work / "app.txt").write_text("remote\n")
    git(work, "commit", "-q", "-am", "remote")
    git(work, "push", "-q", "origin", "HEAD:main")

    done = _update(app)
    assert done.returncode == 1
    assert "refused" in done.stderr.lower()
    assert (app / "app.txt").read_text() == "local edit\n"