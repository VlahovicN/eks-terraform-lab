"""Shared pytest fixtures for every test in the repo."""

import pytest


@pytest.fixture(autouse=True)
def fake_aws_credentials(monkeypatch):
    """Never let a test touch real AWS: moto intercepts calls, these are dummy credentials."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.delenv("AWS_PROFILE", raising=False)
