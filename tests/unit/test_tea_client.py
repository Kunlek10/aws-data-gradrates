import pytest
from unittest.mock import MagicMock, patch

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/extractor"))

from tea_client import build_url, build_legacy_url, _validate, download_report


def test_build_url_district_profile():
    url = build_url("district_profile", 2023)
    assert "2023" in url
    assert "distprof.csv" in url


def test_build_url_cohort_grad_rates():
    url = build_url("cohort_grad_rates", 2022)
    assert "2022" in url
    assert ".xlsx" in url


def test_build_url_unknown_type():
    with pytest.raises(ValueError, match="Unknown report_type"):
        build_url("nonexistent_type", 2023)


def test_build_legacy_url_returns_none_for_non_cohort():
    assert build_legacy_url("district_profile", 2021) is None


def test_validate_raises_on_small_file():
    with pytest.raises(ValueError, match="too small"):
        _validate("district_profile", b"tiny", "text/csv")


def test_validate_raises_on_html_content():
    html = b"<!doctype html><html><body>Error</body></html>"
    with pytest.raises(ValueError, match="HTML page"):
        _validate("district_profile", html, "text/html")


def test_validate_passes_large_csv():
    content = b"col1,col2\n" + b"a,b\n" * 20000
    _validate("district_profile", content, "text/csv")


@patch("tea_client.fetch_file")
def test_download_report_success(mock_fetch):
    mock_resp = MagicMock()
    mock_resp.content = b"col1,col2\n" + b"data,row\n" * 20000
    mock_resp.headers = {"Content-Type": "text/csv"}
    mock_fetch.return_value = mock_resp

    result = download_report("district_profile", 2023)
    assert result.year == 2023
    assert result.report_type == "district_profile"
    assert result.filename == "district_profile_2023.csv"
    assert len(result.content) > 0


@patch("tea_client.fetch_file")
def test_download_report_falls_back_to_legacy(mock_fetch):
    error = Exception("404")
    large_content = b"PK" + b"\x00" * 60000  # fake xlsx magic bytes
    mock_resp = MagicMock()
    mock_resp.content = large_content
    mock_resp.headers = {"Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
    mock_fetch.side_effect = [error, mock_resp]

    result = download_report("cohort_grad_rates", 2021)
    assert result.source_url != build_url("cohort_grad_rates", 2021)
    assert mock_fetch.call_count == 2
