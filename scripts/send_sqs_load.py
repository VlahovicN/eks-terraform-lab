#!/usr/bin/env python3
"""Send test messages to the app2 SQS queue to trigger KEDA (pods) and Karpenter (nodes).

Replaces the `aws sqs send-message` shell loop: messages go out in batches of 10
(the SQS maximum), and the queue depth can be watched while KEDA scales app2.

Example:
    python scripts/send_sqs_load.py --count 45 --profile my-profile --watch
"""

import argparse
import json
import sys
import time
from datetime import UTC, datetime

import boto3
from botocore.exceptions import ClientError

DEFAULT_QUEUE_NAME = "eks-lab-app2-queue"
DEFAULT_REGION = "us-east-1"
BATCH_SIZE = 10  # SQS allows at most 10 messages per send_message_batch call
MAX_COUNT = 1000  # sanity cap so a typo does not flood the queue


def chunks(items, size):
    """Yield successive slices of `items` with at most `size` elements."""
    for start in range(0, len(items), size):
        yield items[start : start + size]


def build_messages(count):
    """Build `count` JSON message bodies the app2 consumer can parse."""
    sent_at = datetime.now(UTC).isoformat()
    return [json.dumps({"id": i, "sent_at": sent_at}) for i in range(1, count + 1)]


def send_messages(sqs, queue_url, bodies):
    """Send all bodies in batches of 10. Returns (sent, failed) counts."""
    sent = failed = 0
    for batch in chunks(bodies, BATCH_SIZE):
        entries = [{"Id": str(n), "MessageBody": body} for n, body in enumerate(batch)]
        response = sqs.send_message_batch(QueueUrl=queue_url, Entries=entries)
        sent += len(response.get("Successful", []))
        failed += len(response.get("Failed", []))
    return sent, failed


def queue_depth(sqs, queue_url):
    """Return (waiting, in_flight) message counts for the queue."""
    attrs = sqs.get_queue_attributes(
        QueueUrl=queue_url,
        AttributeNames=["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"],
    )["Attributes"]
    # The response is a dict with two keys: "Attributes" (the counts we asked for) and
    # "ResponseMetadata" (technical details of the call, which we do not need).
    # The ["Attributes"] at the end picks out only the first one. Same thing in two steps:
    #
    # resp = sqs.get_queue_attributes(
    #     QueueUrl=queue_url,
    #     AttributeNames=["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"],
    # )
    # attrs = resp["Attributes"]
    return (
        int(attrs["ApproximateNumberOfMessages"]),
        int(attrs["ApproximateNumberOfMessagesNotVisible"]),
    )


def watch_queue(sqs, queue_url, interval, timeout):
    """Print the queue depth every `interval` seconds until it is empty or `timeout` passes."""
    deadline = time.monotonic() + timeout
    while True:
        waiting, in_flight = queue_depth(sqs, queue_url)
        print(f"{datetime.now():%H:%M:%S}  waiting={waiting}  in_flight={in_flight}")
        if waiting == 0 and in_flight == 0:
            print("Queue is empty.")
            return
        if time.monotonic() >= deadline:
            print("Stopped watching (timeout), queue is not empty yet.")
            return
        time.sleep(interval)


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--count", type=int, default=45, help="messages to send (default: 45)")
    parser.add_argument("--queue-name", default=DEFAULT_QUEUE_NAME)
    parser.add_argument("--region", default=DEFAULT_REGION)
    parser.add_argument(
        "--profile", default=None, help="AWS CLI profile (default: normal credential chain)"
    )
    parser.add_argument("--watch", action="store_true", help="print queue depth after sending")
    parser.add_argument("--interval", type=int, default=10, help="seconds between depth checks")
    parser.add_argument("--timeout", type=int, default=600, help="max seconds to watch")
    args = parser.parse_args(argv)
    if not 1 <= args.count <= MAX_COUNT:
        parser.error(f"--count must be between 1 and {MAX_COUNT}")
    return args


def main(argv=None):
    args = parse_args(argv)
    session = boto3.Session(profile_name=args.profile, region_name=args.region)
    sqs = session.client("sqs")

    try:
        queue_url = sqs.get_queue_url(QueueName=args.queue_name)["QueueUrl"]
        sent, failed = send_messages(sqs, queue_url, build_messages(args.count))
        print(f"Sent {sent} message(s) to {args.queue_name}, failed: {failed}")
        if args.watch:
            watch_queue(sqs, queue_url, args.interval, args.timeout)
    except ClientError as error:
        print(f"AWS error: {error}", file=sys.stderr)
        return 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
