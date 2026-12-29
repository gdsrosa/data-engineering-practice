import asyncio
from pathlib import Path
from zipfile import ZipFile

import aiohttp

download_uris = [
    "https://divvy-tripdata.s3.amazonaws.com/Divvy_Trips_2018_Q4.zip",
    "https://divvy-tripdata.s3.amazonaws.com/Divvy_Trips_2019_Q1.zip",
    "https://divvy-tripdata.s3.amazonaws.com/Divvy_Trips_2019_Q2.zip",
    "https://divvy-tripdata.s3.amazonaws.com/Divvy_Trips_2019_Q3.zip",
    "https://divvy-tripdata.s3.amazonaws.com/Divvy_Trips_2019_Q4.zip",
    "https://divvy-tripdata.s3.amazonaws.com/Divvy_Trips_2020_Q1.zip",
    "https://divvy-tripdata.s3.amazonaws.com/Divvy_Trips_2220_Q1.zip",
]

# aiohttp cancels any request that takes over 5 minutes in total, which is too
# short for big files. Only give up when the server stops responding.
TIMEOUT = aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=60)


async def download_file(session, uri, output_dir):
    """Download uri into output_dir. Return True if it succeeded."""
    filename = uri.split("/")[-1]
    output_path = Path(output_dir) / filename

    try:
        async with session.get(uri) as response:
            if response.status != 200:
                print(f"Error: Failed to download {filename}. Status code: {response.status}. File not saved. Carrying on with the other files.")
                return False
            with open(output_path, "wb") as file:
                async for chunk in response.content.iter_chunked(64 * 1024):
                    file.write(chunk)
    except (aiohttp.ClientError, asyncio.TimeoutError) as error:
        # remove the partial file if the connection dropped halfway
        output_path.unlink(missing_ok=True)
        print(f"Error: Failed to download {filename}. {error!r}. File not saved. Carrying on with the other files.")
        return False
    return True


def extract_zip(zip_path, output_dir):
    """Extract the zip into output_dir, skipping macOS metadata, then delete it."""
    with ZipFile(zip_path, "r") as zip_file:
        members = [
            name for name in zip_file.namelist()
            if not name.startswith("__MACOSX/")
            and not name.endswith(".DS_Store")
        ]
        zip_file.extractall(path=output_dir, members=members)

    # remove the zip file after extraction
    Path(zip_path).unlink()


async def process_uri(session, uri, output_dir):
    """Download one zip and, if that worked, extract it."""
    if await download_file(session, uri, output_dir):
        zip_path = Path(output_dir) / uri.split("/")[-1]
        # unzipping is blocking work, so run it in a thread to let the other
        # downloads carry on in the meantime
        await asyncio.to_thread(extract_zip, zip_path, output_dir)


async def main():
    # create a directory called downloads if it doesn't exist
    Path("downloads").mkdir(parents=True, exist_ok=True)

    async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
        # start every download at once and wait for all of them to finish
        await asyncio.gather(
            *(process_uri(session, uri, "downloads") for uri in download_uris)
        )


if __name__ == "__main__":
    asyncio.run(main())
