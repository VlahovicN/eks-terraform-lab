import json
import threading

import boto3
import pytest
from moto import mock_aws

import consumer


@pytest.fixture
def queue():
    with mock_aws():
        sqs = boto3.client("sqs", region_name="us-east-1")
        queue_url = sqs.create_queue(QueueName="test-queue")["QueueUrl"]
        config = {"queue_url": queue_url, "work_seconds": 0, "wait_seconds": 0}
        yield sqs, config


def depth(sqs, config):
    attrs = sqs.get_queue_attributes(QueueUrl=config["queue_url"], AttributeNames=["All"])[
        "Attributes"
    ]
    return (
        int(attrs["ApproximateNumberOfMessages"]),
        int(attrs["ApproximateNumberOfMessagesNotVisible"]),
    )


def send(sqs, config, body):
    sqs.send_message(QueueUrl=config["queue_url"], MessageBody=body)


def test_load_config_requires_queue_url():
    with pytest.raises(SystemExit):
        consumer.load_config({})


def test_load_config_uses_defaults_and_overrides():
    config = consumer.load_config({"QUEUE_URL": "q", "WORK_SECONDS": "2.5"})
    assert config == {"queue_url": "q", "work_seconds": 2.5, "wait_seconds": 20}


def test_empty_queue_returns_false(queue):
    sqs, config = queue
    assert consumer.poll_once(sqs, config) is False


def test_valid_message_is_processed_and_deleted(queue):
    sqs, config = queue
    send(sqs, config, json.dumps({"id": 1}))
    assert consumer.poll_once(sqs, config) is True
    assert depth(sqs, config) == (0, 0)


def test_malformed_message_is_dropped_not_retried(queue):
    sqs, config = queue
    send(sqs, config, "this is not json")
    assert consumer.poll_once(sqs, config) is True
    assert depth(sqs, config) == (0, 0)


def test_failed_processing_leaves_message_in_queue(queue, monkeypatch):
    sqs, config = queue
    send(sqs, config, json.dumps({"id": 1}))

    def boom(body, work_seconds):
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(consumer, "handle", boom)
    assert consumer.poll_once(sqs, config) is True
    # not deleted: it is received (in flight) and will reappear after the visibility timeout
    assert depth(sqs, config) == (0, 1)


def test_run_drains_queue_then_stops_when_asked(queue):
    sqs, config = queue
    for i in range(3):
        send(sqs, config, json.dumps({"id": i}))

    stop = threading.Event()
    worker = threading.Thread(target=consumer.run, args=(sqs, config, stop))
    worker.start()
    deadline = threading.Event()
    for _ in range(100):
        if depth(sqs, config) == (0, 0):
            break
        deadline.wait(0.05)
    stop.set()
    worker.join(timeout=5)

    assert not worker.is_alive()
    assert depth(sqs, config) == (0, 0)
