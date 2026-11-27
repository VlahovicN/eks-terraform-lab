import json

import boto3
import pytest
from moto import mock_aws

import send_sqs_load as load

QUEUE_NAME = "eks-lab-app2-queue"


@pytest.fixture
def sqs_queue():
    with mock_aws():
        sqs = boto3.client("sqs", region_name="us-east-1")
        queue_url = sqs.create_queue(QueueName=QUEUE_NAME)["QueueUrl"]
        yield sqs, queue_url


def test_chunks_splits_into_batches_of_at_most_size():
    assert [len(c) for c in load.chunks(list(range(25)), 10)] == [10, 10, 5]
    assert list(load.chunks([], 10)) == []


def test_build_messages_are_parseable_json_with_sequential_ids():
    bodies = load.build_messages(3)
    assert [json.loads(b)["id"] for b in bodies] == [1, 2, 3]


def test_send_messages_delivers_everything_in_batches(sqs_queue):
    sqs, queue_url = sqs_queue
    sent, failed = load.send_messages(sqs, queue_url, load.build_messages(25))
    assert (sent, failed) == (25, 0)
    assert load.queue_depth(sqs, queue_url) == (25, 0)


def test_main_sends_requested_count_and_returns_zero(sqs_queue):
    sqs, queue_url = sqs_queue
    assert load.main(["--count", "12"]) == 0
    assert load.queue_depth(sqs, queue_url) == (12, 0)


def test_main_returns_error_for_missing_queue():
    with mock_aws():
        assert load.main(["--count", "1", "--queue-name", "does-not-exist"]) == 1


@pytest.mark.parametrize("count", ["0", "1001"])
def test_main_rejects_out_of_range_count(count):
    with pytest.raises(SystemExit):
        load.main(["--count", count])
