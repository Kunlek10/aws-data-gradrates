import json
import pytest
from unittest.mock import MagicMock, patch
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../lambda/extractor"))

os.environ["DATA_LAKE_BUCKET"] = "test-bucket"
os.environ["ALERT_TOPIC_ARN"] = "arn:aws:sns:us-east-1:123456789012:test-topic"


@patch("handler.sns")
@patch("handler.s3")
@patch("handler.download_report")
def test_handler_uploads_all_report_types(mock_download, mock_s3, mock_sns):
    large_bytes = b"data" * 50000
    mock_download.return_value = MagicMock(
        content=large_bytes,
        content_type="text/csv",
        filename="district_profile_2023.csv",
        source_url="https://example.com/file.csv",
    )
    mock_s3.put_object = MagicMock()
    mock_sns.publish = MagicMock()

    from handler import lambda_handler
    result = lambda_handler({"year": 2023, "report_types": ["district_profile"]}, {})

    assert len(result["uploaded"]) == 1
    assert len(result["failed"]) == 0
    mock_s3.put_object.assert_called_once()


@patch("handler.sns")
@patch("handler.s3")
@patch("handler.download_report")
def test_handler_dry_run_skips_s3_upload(mock_download, mock_s3, mock_sns):
    mock_download.return_value = MagicMock(
        content=b"data" * 50000,
        content_type="text/csv",
        filename="district_profile_2023.csv",
        source_url="https://example.com/file.csv",
    )

    from handler import lambda_handler
    result = lambda_handler({"year": 2023, "report_types": ["district_profile"], "dry_run": True}, {})

    assert len(result["uploaded"]) == 1
    mock_s3.put_object.assert_not_called()


@patch("handler.sns")
@patch("handler.s3")
@patch("handler.download_report")
def test_handler_raises_when_all_fail(mock_download, mock_s3, mock_sns):
    mock_download.side_effect = RuntimeError("Connection refused")
    mock_sns.publish = MagicMock()

    from handler import lambda_handler
    with pytest.raises(RuntimeError, match="All extractions failed"):
        lambda_handler({"year": 2023, "report_types": ["district_profile"]}, {})
