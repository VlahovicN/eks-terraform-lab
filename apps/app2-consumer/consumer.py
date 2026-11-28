"""app2 consumer: reads messages from an SQS queue, "processes" them, then deletes them.

This is the real workload behind app2. KEDA scales the number of these pods from the queue
depth, and because every pod actually drains the queue, scale-down is visible too.

Configuration (environment variables):
    QUEUE_URL          required, full SQS queue URL
    WORK_SECONDS       simulated processing time per message (default 5)
    WAIT_TIME_SECONDS  SQS long-poll wait, 1-20 (default 20) 

AWS credentials: nothing to configure. In the pod, EKS Pod Identity injects them and boto3
picks them up automatically. Locally boto3 uses your normal AWS credential chain.
"""

import json
import logging
import os
import signal
import sys
import threading
import time

import boto3
from botocore.exceptions import ClientError

log = logging.getLogger("app2-consumer")

ERROR_BACKOFF_SECONDS = 5


def load_config(env=None):
    """Read the settings from the environment. Exits with a message if QUEUE_URL is missing."""
    env = os.environ if env is None else env
    queue_url = env.get("QUEUE_URL")
    if not queue_url:
        raise SystemExit("QUEUE_URL is required")
    return {
        "queue_url": queue_url,
        "work_seconds": float(env.get("WORK_SECONDS", "5")),
        "wait_seconds": int(env.get("WAIT_TIME_SECONDS", "20")),
    }


def handle(body, work_seconds):
    """Process one message body. Raises ValueError if the body is not valid JSON."""
    data = json.loads(body)
    log.info("processing message id=%s", data.get("id"))
    time.sleep(work_seconds)  # stands in for real work
    log.info("finished message id=%s", data.get("id"))


def poll_once(sqs, config):
    """Receive at most one message, handle it and delete it. Returns True if one was received.

    One message at a time on purpose: if the pod is told to stop (SIGTERM), there is never a
    batch of received-but-unprocessed messages left hidden until their visibility timeout ends.
    """
    response = sqs.receive_message(
        QueueUrl=config["queue_url"],
        MaxNumberOfMessages=1,
        WaitTimeSeconds=config["wait_seconds"],
    )
    messages = response.get("Messages", [])
    if not messages:
        return False

    message = messages[0]
    try:
        handle(message["Body"], config["work_seconds"])
    except ValueError:
        # Malformed message: retrying can never succeed, so drop it instead of looping forever.
        # (A real system would send it to a dead-letter queue.)
        log.warning("dropping malformed message %s", message["MessageId"])
    except Exception:
        # Do NOT delete: SQS makes the message visible again after the visibility timeout.
        log.exception("failed to process message %s, leaving it in the queue", message["MessageId"])
        return True

    sqs.delete_message(QueueUrl=config["queue_url"], ReceiptHandle=message["ReceiptHandle"])
    return True


def run(sqs, config, stop):
    """Poll until `stop` (a threading.Event) is set. The message in progress is always finished."""
    while not stop.is_set():
        try:
            poll_once(sqs, config)
        except ClientError:
            log.exception("SQS error, retrying in %ss", ERROR_BACKOFF_SECONDS)
            stop.wait(ERROR_BACKOFF_SECONDS)  # returns early if we are told to stop


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config()

    stop = threading.Event()

    def request_stop(signum, _frame):
        log.info("received signal %s, finishing the current message and stopping", signum)
        stop.set()

    # Kubernetes sends SIGTERM when it removes the pod (scale-down, node drain, rollout).
    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    log.info("starting, queue=%s", config["queue_url"])
    run(boto3.client("sqs"), config, stop)
    log.info("stopped cleanly")
    return 0


if __name__ == "__main__":
    sys.exit(main())
