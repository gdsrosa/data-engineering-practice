from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import pandas as pd
import requests
from bs4 import BeautifulSoup


WEATHER_DATA_URL = "https://www.ncei.noaa.gov/data/local-climatological-data/access/2021/"
DOWNLOAD_DIR = Path(__file__).parent / "downloads"
TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M"
TEMPERATURE_COLUMN = "HourlyDryBulbTemperature"


def fetch_listing(url):
    """Return the HTML of the directory listing."""
    response = requests.get(url, timeout=120)
    response.raise_for_status()
    return response.text


def parse_listing(html):
    """Return a list of (href, last_modified) tuples, one per CSV file."""
    soup = BeautifulSoup(html, "html.parser")

    listings = []
    for row in soup.find_all("tr"): 
        link = row.find("a", href=True)
        if link is None or not link["href"].endswith(".csv"):
            continue  # header, separator or parent directory

        cells = row.find_all("td")
        last_modified = datetime.strptime(cells[1].get_text(strip=True), TIMESTAMP_FORMAT)
        listings.append((link["href"], last_modified))

    return listings


def select_file(listings):
    """Return the most recently modified file, breaking ties alphabetically."""
    if not listings:
        raise ValueError("The listing contains no CSV files.")

    latest = max(last_modified for _, last_modified in listings)
    candidates = [href for href, last_modified in listings if last_modified == latest]
    return min(candidates), latest


def download_file(url, destination):
    """Save the file at url to destination, byte for byte."""
    response = requests.get(url, timeout=120)
    response.raise_for_status()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(response.content)


def find_hottest_records(df):
    """Return every row tied for the highest numeric temperature."""
    temperatures = pd.to_numeric(df[TEMPERATURE_COLUMN], errors="coerce")
    if temperatures.isna().all():
        raise ValueError(f"No usable values in {TEMPERATURE_COLUMN}.")

    return df[temperatures == temperatures.max()]


def main():
    html = fetch_listing(WEATHER_DATA_URL)
    listings = parse_listing(html)
    filename, last_modified = select_file(listings)
    print(f"Selected {filename} (last modified {last_modified}) from {len(listings)} files")

    destination = DOWNLOAD_DIR / filename
    download_file(urljoin(WEATHER_DATA_URL, filename), destination)

    df = pd.read_csv(destination, low_memory=False)
    hottest = find_hottest_records(df)
    print(f"{len(hottest)} of {len(df)} records share the highest {TEMPERATURE_COLUMN}:")
    # Most of the columns are empty for any given record, so hide those.
    print(hottest.dropna(axis="columns", how="all").to_string(index=False))


if __name__ == "__main__":
    main()
