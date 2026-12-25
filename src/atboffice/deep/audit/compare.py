# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Compare what ATBOffice and LibreOffice keep of the same files (#1009).

Both open a file and save it in the modern format of its kind. A difference counts only
where LibreOffice keeps something that ATBOffice drops, so every entry of the report is a gap
that can be closed. Each side runs in processes of its own, which may hang or crash.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import shutil
import signal
import subprocess
import tempfile
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

from atboffice.deep.audit.core import EXT_TO_APP
from atboffice.deep.audit.signals import is_lost, package_signals
from atboffice.model.content_type import mismatched_extension

logger = logging.getLogger(__name__)

TARGETS = {"word": "docx", "excel": "xlsx", "powerpoint": "pptx"}
#: Files each process takes before it is replaced
BATCH = 40


def find_soffice() -> str | None:
    """The LibreOffice command, or None when it is not installed."""
    return shutil.which("soffice") or shutil.which("libreoffice")


def _app_of(path: Path) -> str:
    """The application of the content; a file with a wrong extension goes by its name."""
    real = mismatched_extension(path) or path.suffix.lower()
    return EXT_TO_APP.get(real) or EXT_TO_APP[path.suffix.lower()]


# -- ATBOffice ----------------------------------------------------------------


def convert_with_atboffice(source: Path, target: Path) -> None:
    """Open ``source`` as the editor does, lay it out, and save it as ``target``."""
    app = _app_of(source)
    if app == "word":
        from atboffice.modules.writer.io import write_docx
        from atboffice.modules.writer.io.adapters import read_document
        from atboffice.modules.writer.layout.pagination import paginate_document

        document = read_document(source).model
        # Layout updates page fields in the document, which are then saved.
        paginate_document(document)
        target.write_bytes(write_docx(document))
    elif app == "excel":
        from atboffice.modules.spreadsheet.io.adapters import read_workbook
        from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx

        target.write_bytes(write_xlsx(read_workbook(source).model))
    else:
        from atboffice.modules.presentation.io import write_pptx
        from atboffice.modules.presentation.io.adapters import read_presentation

        target.write_bytes(write_pptx(read_presentation(source).model))


def _atb_worker(jobs: Sequence[tuple[str, str]], results: Any) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    for source, target in jobs:
        try:
            convert_with_atboffice(Path(source), Path(target))
            results.send("ok")
        except Exception as err:
            results.send(f"rejected: {type(err).__name__}: {err}"[:300])
    results.close()
    del app


def _run_atboffice(jobs: Sequence[tuple[Path, Path]], timeout: float) -> list[str]:
    """Status of each job; a file that hangs or crashes ends its process, not the batch."""
    context = multiprocessing.get_context("spawn")
    done: list[str] = []
    while len(done) < len(jobs):
        ours, theirs = context.Pipe(duplex=False)
        rest = [(str(a), str(b)) for a, b in jobs[len(done) :]]
        process = context.Process(target=_atb_worker, args=(rest, theirs))
        process.start()
        theirs.close()
        # Starting the process and importing the suite is not the file's time.
        allowed = timeout + 60
        try:
            while len(done) < len(jobs):
                if not ours.poll(allowed):
                    done.append("timeout")
                    break
                done.append(ours.recv())
                allowed = timeout
        except EOFError:
            process.join(5)
            done.append(f"crash: exit code {process.exitcode}")
        finally:
            ours.close()
            if process.is_alive() and len(done) < len(jobs):
                process.kill()
            process.join(10)
            if process.is_alive():
                process.kill()
                process.join()
    return done


# -- LibreOffice --------------------------------------------------------------


def _soffice(command: str, profile: Path, kind: str, out: Path, files: list[Path], timeout: float):
    """One LibreOffice run; False when it had to be stopped."""
    process = subprocess.Popen(
        [
            command,
            f"-env:UserInstallation={profile.as_uri()}",
            "--headless",
            "--convert-to",
            kind,
            "--outdir",
            str(out),
            *map(str, files),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name != "nt",
    )
    try:
        process.wait(timeout)
        return True
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            process.kill()
        else:  # soffice is a wrapper: stop the program it started as well
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        return False


def _run_libreoffice(
    command: str, jobs: Sequence[tuple[Path, Path]], work: Path, timeout: float
) -> list[str]:
    """Convert each source to its target, all at once and then one by one what is missing."""
    profile, inbox = work / "profile", work / "in"
    inbox.mkdir(parents=True)
    staged: list[Path] = []
    for number, (source, target) in enumerate(jobs):
        # A name of its own: files of one name but other extensions share a target.
        copy = inbox / f"{number}{source.suffix.lower()}"
        shutil.copyfile(source, copy)
        staged.append(copy)
        target.parent.mkdir(parents=True, exist_ok=True)

    def made(number: int) -> Path:
        return jobs[number][1].parent / f"{number}{jobs[number][1].suffix}"

    status = ["" for _ in jobs]
    for kind in {target.suffix for _, target in jobs}:
        numbers = [n for n, (_, target) in enumerate(jobs) if target.suffix == kind]
        out = jobs[numbers[0]][1].parent
        limit = 60 + min(timeout, 10) * len(numbers)
        _soffice(command, profile, kind[1:], out, [staged[n] for n in numbers], limit)
        for number in numbers:
            if not made(number).exists():
                ended = _soffice(command, profile, kind[1:], out, [staged[number]], timeout + 20)
                status[number] = "rejected" if ended else "timeout"
            if made(number).exists():
                made(number).replace(jobs[number][1])
                status[number] = "ok"
    return status


# -- the comparison -----------------------------------------------------------


def _signals(app: str, path: Path) -> dict[str, int] | None:
    try:
        return package_signals(app, path)
    except Exception:
        logger.warning("Could not measure %s", path, exc_info=True)
        return None


def _entry(source: Path, ours: Path, theirs: Path, atb: str, office: str) -> dict[str, Any]:
    app = _app_of(source)
    entry: dict[str, Any] = {
        "file": source.name,
        "path": str(source),
        "app": app,
        "atb_status": atb,
        "lo_status": office,
        "metrics": {},
        "lost": [],
    }
    if atb != "ok" or office != "ok":
        return entry
    kept, reference = _signals(app, ours), _signals(app, theirs)
    if kept is None or reference is None:
        return entry
    modern = (mismatched_extension(source) or source.suffix.lower())[-1:] in "xm"
    original = _signals(app, source) if modern else None
    for name in sorted({*kept, *reference, *(original or {})}):
        before = None if original is None else original.get(name, 0)
        row = {"orig": before, "atb": kept.get(name, 0), "lo": reference.get(name, 0)}
        entry["metrics"][name] = row
        if is_lost(name, before, row["atb"], row["lo"]):
            entry["lost"].append(name)
    return entry


def compare_batch(files: Sequence[Path], command: str, timeout: float) -> list[dict[str, Any]]:
    """Compare ``files``; both applications start afresh for them."""
    with tempfile.TemporaryDirectory(prefix="atb-compare-", ignore_cleanup_errors=True) as scratch:
        root = Path(scratch)
        jobs: dict[str, list[tuple[Path, Path]]] = {"atb": [], "lo": []}
        for side, pairs in jobs.items():
            (root / side).mkdir()
            for number, source in enumerate(files):
                kind = TARGETS[_app_of(source)]
                pairs.append((source, root / side / f"file{number}.{kind}"))
        atb = _run_atboffice(jobs["atb"], timeout)
        office = _run_libreoffice(command, jobs["lo"], root / "work", timeout)
        return [
            _entry(source, jobs["atb"][n][1], jobs["lo"][n][1], atb[n], office[n])
            for n, source in enumerate(files)
        ]


def compare_files(
    files: Sequence[Path],
    command: str,
    *,
    workers: int = 2,
    timeout: float = 30.0,
    report: Callable[[dict[str, Any]], None] | None = None,
) -> list[dict[str, Any]]:
    """Compare all ``files`` in ``workers`` batches at a time, each with its own profile."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    batches = [files[i : i + BATCH] for i in range(0, len(files), BATCH)]
    entries: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        running = [pool.submit(compare_batch, batch, command, timeout) for batch in batches]
        for future in as_completed(running):
            for entry in future.result():
                entries.append(entry)
                if report is not None:
                    report(entry)
    return entries


def summary_table(entries: Iterable[dict[str, Any]], examples: int = 3) -> str:
    """A Markdown summary: what opens where, then "ATB loses, LO keeps" for each metric."""
    entries = list(entries)
    lines = [
        "| | Files | ATBOffice opens | LibreOffice opens | Only LibreOffice opens |",
        "|---|---|---|---|---|",
    ]
    for app in TARGETS:
        own = [e for e in entries if e["app"] == app]
        ours = sum(e["atb_status"] == "ok" for e in own)
        theirs = sum(e["lo_status"] == "ok" for e in own)
        only = sum(e["lo_status"] == "ok" != e["atb_status"] for e in own)
        lines.append(f"| {app} | {len(own)} | {ours} | {theirs} | {only} |")
    lost: dict[tuple[str, str], list[tuple[int, str]]] = defaultdict(list)
    for entry in entries:
        for name in entry["lost"]:
            row = entry["metrics"][name]
            lost[(entry["app"], name)].append((abs(row["lo"] - row["atb"]), entry["file"]))
    lines += [
        "",
        "| App | ATBOffice loses, LibreOffice keeps | Files | Largest |",
        "|---|---|---|---|",
    ]
    for (app, name), found in sorted(lost.items(), key=lambda item: (-len(item[1]), item[0])):
        largest = ", ".join(
            f"{file} ({count})" for count, file in sorted(found)[: -examples - 1 : -1]
        )
        lines.append(f"| {app} | {name} | {len(found)} | {largest} |")
    if not lost:
        lines.append("| | nothing | 0 | |")
    return "\n".join(lines)


def run_comparison(
    files: Sequence[Path], *, workers: int, timeout: float, output: Path | None
) -> int:
    """The ``--compare-libreoffice`` mode of the corpus audit; returns its exit code."""
    import json

    command = find_soffice()
    if command is None:
        print("LibreOffice (soffice) is not installed; the comparison is skipped.")
        return 0
    start = time.time()
    done = 0
    stream = open(output, "w", encoding="utf-8") if output is not None else None

    def report(entry: dict[str, Any]) -> None:
        nonlocal done
        done += 1
        if stream is not None:
            stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
            stream.flush()
        if done % 100 == 0 or done == len(files):
            print(f"[{done}/{len(files)}] compared ({time.time() - start:.0f}s)", flush=True)

    try:
        entries = compare_files(files, command, workers=workers, timeout=timeout, report=report)
    finally:
        if stream is not None:
            stream.close()
    table = summary_table(entries)
    print("\n" + table)
    if output is not None:
        output.with_suffix(".md").write_text(table + "\n", encoding="utf-8")
    return 0
