import pytest
from unittest.mock import patch, MagicMock
from friday.tools.web import web_search, read_page


def test_read_page_rejects_localhost():
    result = read_page("http://localhost:8080/x", dry_run=False)
    assert result["success"] is False
    assert "Blocked" in result["message"]


def test_read_page_rejects_loopback_ip():
    result = read_page("http://127.0.0.1:8080/x", dry_run=False)
    assert result["success"] is False
    assert "Blocked" in result["message"]


def test_read_page_rejects_private_range():
    result = read_page("http://192.168.1.10/x", dry_run=False)
    assert result["success"] is False
    assert "Blocked" in result["message"]


def test_read_page_rejects_file_scheme():
    result = read_page("file:///etc/passwd", dry_run=False)
    assert result["success"] is False
    assert "Blocked" in result["message"]


def test_read_page_rejects_non_http_scheme():
    result = read_page("ftp://example.com/x", dry_run=False)
    assert result["success"] is False
    assert "Blocked" in result["message"]


def test_read_page_redirect_to_private_blocked():
    with patch("friday.tools.web.httpx.Client") as mock_client_cls, \
         patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.215.14", 80))]):
        mock_client = mock_client_cls.return_value.__enter__.return_value
        mock_client.get.return_value.url = "http://127.0.0.1/private-after-redirect"
        mock_client.get.return_value.text = "<html><body><p>Hello</p></body></html>"
        result = read_page("https://example.com/public", dry_run=False)
        assert result["success"] is False
        assert "Blocked" in result["message"]


def test_web_search_network_failure_returns_error():
    with patch("ddgs.DDGS") as mock_ddgs_cls:
        mock_ddgs = mock_ddgs_cls.return_value.__enter__.return_value
        mock_ddgs.text.side_effect = RuntimeError("network is down")
        result = web_search("python tutorials", dry_run=False)
        assert result["success"] is False
        assert "network is down" in result["message"]


def test_read_page_network_failure_returns_error():
    with patch("friday.tools.web.httpx.Client") as mock_client_cls:
        mock_client = mock_client_cls.return_value.__enter__.return_value
        mock_client.get.side_effect = RuntimeError("connection refused")
        result = read_page("https://example.com/x", dry_run=False)
        assert result["success"] is False
        assert "connection refused" in result["message"]


def test_web_search_dry_run():
    result = web_search("python tutorials", max_results=3, dry_run=True)
    assert result["success"] is True
    assert "[DRY RUN]" in result["message"]
