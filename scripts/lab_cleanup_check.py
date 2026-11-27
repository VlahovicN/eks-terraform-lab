#!/usr/bin/env python3
"""Check for AWS resources that keep costing money after the lab should be gone.

Read-only: it only lists things and never deletes anything. Run it after `terraform destroy`.

Why it exists: nodes launched by Karpenter are not in the Terraform state, so
`terraform destroy` does not remove them. They keep costing money and can block the
VPC from being deleted. The script also catches the usual leftovers (NAT gateways,
load balancers, unattached volumes, unused Elastic IPs) and a cluster you forgot about.

Exit code: 0 = nothing found, 1 = something is still there, 2 = a check failed (AWS error).

Example:
    python scripts/lab_cleanup_check.py --profile my-profile
"""

import argparse
import sys

import boto3
from botocore.exceptions import ClientError

DEFAULT_REGION = "us-east-1"


def tag_value(tags, key):
    """Return the value of tag `key` from a boto3 tag list, or None."""
    return next((tag["Value"] for tag in tags or [] if tag["Key"] == key), None)


def find_eks_clusters(session):
    eks = session.client("eks")
    names = [
        name for page in eks.get_paginator("list_clusters").paginate() for name in page["clusters"]
    ]
    return [f"EKS cluster {name} (control plane ~$0.10/h)" for name in names]


def find_ec2_instances(session):
    ec2 = session.client("ec2")
    pages = ec2.get_paginator("describe_instances").paginate(
        Filters=[
            {
                "Name": "instance-state-name",
                "Values": ["pending", "running", "stopping", "stopped"],
            }
        ]
    )
    findings = []
    for page in pages:
        for reservation in page["Reservations"]:
            for instance in reservation["Instances"]:
                tags = instance.get("Tags")
                name = tag_value(tags, "Name") or "-"
                note = ""
                if tag_value(tags, "karpenter.sh/nodepool"):
                    note = " [launched by Karpenter, not in Terraform state]"
                findings.append(
                    f"EC2 {instance['InstanceId']} {instance['InstanceType']} "
                    f"{instance['State']['Name']} name={name}{note}"
                )
    return findings


def find_nat_gateways(session):
    ec2 = session.client("ec2")
    pages = ec2.get_paginator("describe_nat_gateways").paginate(
        Filter=[{"Name": "state", "Values": ["pending", "available"]}]
    )
    return [
        f"NAT gateway {gateway['NatGatewayId']} (~$0.045/h + data)"
        for page in pages
        for gateway in page["NatGateways"]
    ]


def find_load_balancers(session):
    elb = session.client("elbv2")
    pages = elb.get_paginator("describe_load_balancers").paginate()
    return [
        f"Load balancer {lb['LoadBalancerName']} ({lb['Type']})"
        for page in pages
        for lb in page["LoadBalancers"]
    ]


def find_unattached_volumes(session):
    ec2 = session.client("ec2")
    pages = ec2.get_paginator("describe_volumes").paginate(
        Filters=[{"Name": "status", "Values": ["available"]}]
    )
    return [
        f"Unattached EBS volume {volume['VolumeId']} ({volume['Size']} GiB)"
        for page in pages
        for volume in page["Volumes"]
    ]


def find_unassociated_addresses(session):
    ec2 = session.client("ec2")
    addresses = ec2.describe_addresses()["Addresses"]
    return [
        f"Unassociated Elastic IP {address['PublicIp']}"
        for address in addresses
        if "AssociationId" not in address
    ]


# (title, function) pairs, run in this order
CHECKS = [
    ("EKS clusters", find_eks_clusters),
    ("EC2 instances", find_ec2_instances),
    ("NAT gateways", find_nat_gateways),
    ("Load balancers", find_load_balancers),
    ("Unattached EBS volumes", find_unattached_volumes),
    ("Unassociated Elastic IPs", find_unassociated_addresses),
]


def run_checks(session):
    """Run every check. Returns (findings, errors): lists of printable lines."""
    findings, errors = [], []
    for title, check in CHECKS:
        try:
            found = check(session)
        except ClientError as error:
            print(f"[?]  {title}: could not check ({error})")
            errors.append(title)
            continue
        if found:
            print(f"[!]  {title}: {len(found)} found")
            for line in found:
                print(f"       - {line}")
            findings.extend(found)
        else:
            print(f"[ok] {title}")
    return findings, errors


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--region", default=DEFAULT_REGION)
    parser.add_argument(
        "--profile", default=None, help="AWS CLI profile (default: normal credential chain)"
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    session = boto3.Session(profile_name=args.profile, region_name=args.region)
    print(f"Checking region {args.region} ...")
    findings, errors = run_checks(session)
    if findings:
        print(f"\n{len(findings)} resource(s) still exist - they may be costing money.")
        return 1
    if errors:
        print("\nNothing found, but some checks could not run (see [?] above).")
        return 2
    print("\nAll clear.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
