"""Unit tests for Exercise-1. Run with `docker-compose up test`.

No internet access: a small aiohttp server on localhost plays the part of the
real website. Every test runs inside a temporary directory, so the real
downloads folder is never touched.
"""
import asyncio
import io
from zipfile import ZipFile

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

import main


def make_zip(files):
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as zip_file:
        for name, content in files.items():
            zip_file.writestr(name, content)
    return buffer.getvalue()


def reply(body=b"", status=200):
    """Build a server handler that always gives the same answer."""

    async def handler(request):
        return web.Response(body=body, status=status)

    return handler


async def drop_connection(request):
    """Promise 100 bytes, send 7, then hang up."""
    response = web.StreamResponse()
    response.content_length = 100
    await response.prepare(request)
    await response.write(b"partial")
    request.transport.close()
    return response


def make_server(handlers):
    app = web.Application()
    for name, handler in handlers.items():
        app.router.add_get(f"/{name}", handler)
    return TestServer(app)


def run_download(handler, output_dir):
    """Run download_file for trips.zip against a local server."""

    async def _run():
        async with make_server({"trips.zip": handler}) as server:
            async with aiohttp.ClientSession() as session:
                uri = str(server.make_url("/trips.zip"))
                return await main.download_file(session, uri, output_dir)

    return asyncio.run(_run())


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    """main() uses a path relative to the working directory, so isolate it."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def downloads(workdir):
    path = workdir / "downloads"
    path.mkdir()
    return path


@pytest.fixture
def run_main(monkeypatch):
    """Run main() with download_uris pointing at a local server."""

    def _run_main(handlers):
        async def _run():
            async with make_server(handlers) as server:
                uris = [str(server.make_url(f"/{name}")) for name in handlers]
                monkeypatch.setattr(main, "download_uris", uris)
                await main.main()

        asyncio.run(_run())

    return _run_main


# download_file


def test_download_file_writes_all_content(downloads):
    body = b"0123456789" * 50_000  # bigger than one chunk

    assert run_download(reply(body), "downloads") is True

    assert (downloads / "trips.zip").read_bytes() == body


def test_download_file_saves_to_given_directory(workdir):
    output_dir = workdir / "data" / "raw"
    output_dir.mkdir(parents=True)

    assert run_download(reply(b"abc"), str(output_dir)) is True

    assert (output_dir / "trips.zip").read_bytes() == b"abc"
    assert not (workdir / "downloads").exists()


@pytest.mark.parametrize("status", [403, 404, 500])
def test_download_file_reports_http_errors(downloads, capsys, status):
    assert run_download(reply(b"error page", status), "downloads") is False

    output = capsys.readouterr().out
    assert "trips.zip" in output
    assert str(status) in output
    assert list(downloads.iterdir()) == []


def test_download_file_removes_partial_file(downloads, capsys):
    assert run_download(drop_connection, "downloads") is False

    assert "trips.zip" in capsys.readouterr().out
    assert list(downloads.iterdir()) == []


# extract_zip


def test_extract_zip_skips_macos_metadata_and_removes_zip(downloads):
    zip_path = downloads / "trips.zip"
    zip_path.write_bytes(make_zip({
        "trips.csv": "id\n1\n",
        "__MACOSX/._trips.csv": "junk",
        ".DS_Store": "junk",
        "nested/.DS_Store": "junk",
    }))

    main.extract_zip(zip_path, downloads)

    assert [p.name for p in downloads.rglob("*")] == ["trips.csv"]
    assert (downloads / "trips.csv").read_text() == "id\n1\n"


# main


def test_main_creates_downloads_directory(workdir, run_main):
    run_main({})

    assert (workdir / "downloads").is_dir()


def test_main_keeps_existing_downloads(downloads, run_main):
    (downloads / "existing.csv").write_text("keep me")

    run_main({})

    assert (downloads / "existing.csv").read_text() == "keep me"


def test_main_extracts_every_zip(downloads, run_main):
    run_main({
        "a.zip": reply(make_zip({"a.csv": "id\n1\n"})),
        "b.zip": reply(make_zip({"b.csv": "id\n2\n"})),
    })

    assert sorted(p.name for p in downloads.iterdir()) == ["a.csv", "b.csv"]
    assert (downloads / "a.csv").read_text() == "id\n1\n"
    assert (downloads / "b.csv").read_text() == "id\n2\n"


def test_main_continues_after_failed_downloads(downloads, run_main):
    run_main({
        "missing.zip": reply(status=404),
        "dropped.zip": drop_connection,
        "good.zip": reply(make_zip({"good.csv": "id\n1\n"})),
    })

    assert [p.name for p in downloads.iterdir()] == ["good.csv"]


def test_main_downloads_at_the_same_time(downloads, run_main):
    arrived = []
    both_arrived = asyncio.Event()

    async def handler(request):
        # Only answer once both requests are in. If the downloads ran one by
        # one, the first would wait here for the second and time out.
        arrived.append(request.path)
        if len(arrived) == 2:
            both_arrived.set()
        try:
            await asyncio.wait_for(both_arrived.wait(), timeout=2)
        except asyncio.TimeoutError:
            return web.Response(status=500)
        name = request.path.strip("/").replace(".zip", ".csv")
        return web.Response(body=make_zip({name: "id\n"}))

    run_main({"a.zip": handler, "b.zip": handler})

    assert sorted(p.name for p in downloads.iterdir()) == ["a.csv", "b.csv"]
