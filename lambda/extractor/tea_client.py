import logging
import time
from dataclasses import dataclass
from typing import Optional
import requests

logger = logging.getLogger(__name__)

# TEA publishes graduation rate files at these URL patterns.
# URLs verified against tea.texas.gov as of 2024; update if TEA restructures.
TEA_URLS = {
    "cohort_grad_rates": "https://tea.texas.gov/sites/default/files/4yr_grad_{year}.xlsx",
    "district_profile": "https://rptsvr1.tea.texas.gov/perfreport/tapr/{year}/xls/distprof.csv",
    "campus_profile": "https://rptsvr1.tea.texas.gov/perfreport/tapr/{year}/xls/campprof.csv",
}

# Older years use a slightly different URL pattern for cohort grad rates
TEA_URLS_LEGACY = {
    "cohort_grad_rates": "https://tea.texas.gov/sites/default/files/4-year_grad_{year}.xlsx",
}

EXPECTED_EXTENSIONS = {
    "cohort_grad_rates": ".xlsx",
    "district_profile": ".csv",
    "campus_profile": ".csv",
}

MIN_FILE_SIZES = {
    "cohort_grad_rates": 50_000,   # bytes - Excel file should be at least 50 KB
    "district_profile": 100_000,
    "campus_profile": 100_000,
}


@dataclass
class DownloadResult:
    report_type: str
    year: int
    filename: str
    content: bytes
    content_type: str
    source_url: str


def build_url(report_type: str, year: int) -> str:
    template = TEA_URLS.get(report_type)
    if not template:
        raise ValueError(f"Unknown report_type: {report_type}")
    return template.format(year=year)


def build_legacy_url(report_type: str, year: int) -> Optional[str]:
    template = TEA_URLS_LEGACY.get(report_type)
    if not template:
        return None
    return template.format(year=year)


def fetch_file(url: str, max_retries: int = 3, timeout: int = 60) -> requests.Response:
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; AWS Lambda data pipeline; research use)"
    }
    last_exc = None
    for attempt in range(max_retries):
        try:
            resp = requests.get(url, headers=headers, timeout=timeout, stream=False)
            resp.raise_for_status()
            return resp
        except requests.RequestException as e:
            last_exc = e
            wait = 2 ** attempt
            logger.warning("Attempt %d failed for %s: %s. Retrying in %ds", attempt + 1, url, e, wait)
            time.sleep(wait)
    raise last_exc


def download_report(report_type: str, year: int) -> DownloadResult:
    primary_url = build_url(report_type, year)
    legacy_url = build_legacy_url(report_type, year)

    resp = None
    used_url = primary_url
    try:
        resp = fetch_file(primary_url)
    except Exception as primary_err:
        logger.warning("Primary URL failed: %s", primary_err)
        if legacy_url:
            logger.info("Trying legacy URL: %s", legacy_url)
            try:
                resp = fetch_file(legacy_url)
                used_url = legacy_url
            except Exception as legacy_err:
                raise RuntimeError(
                    f"Both primary and legacy URLs failed for {report_type}/{year}. "
                    f"Primary: {primary_err}. Legacy: {legacy_err}"
                ) from legacy_err
        else:
            raise

    content = resp.content
    _validate(report_type, content, resp.headers.get("Content-Type", ""))
    ext = EXPECTED_EXTENSIONS[report_type]
    filename = f"{report_type}_{year}{ext}"
    return DownloadResult(
        report_type=report_type,
        year=year,
        filename=filename,
        content=content,
        content_type=resp.headers.get("Content-Type", "application/octet-stream"),
        source_url=used_url,
    )


def _validate(report_type: str, content: bytes, content_type: str) -> None:
    min_size = MIN_FILE_SIZES.get(report_type, 1000)
    if len(content) < min_size:
        raise ValueError(
            f"Downloaded file for {report_type} is too small ({len(content)} bytes, "
            f"expected >= {min_size}). May be an error page."
        )
    # Reject obvious HTML error pages
    if content[:15].lower().startswith(b"<!doctype") or content[:6].lower() == b"<html>":
        raise ValueError(f"Downloaded content for {report_type} appears to be an HTML page, not data.")
