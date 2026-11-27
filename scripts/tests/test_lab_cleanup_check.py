import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

import lab_cleanup_check as cleanup


@pytest.fixture
def aws():
    with mock_aws():
        yield


def test_tag_value_finds_key_or_returns_none():
    tags = [{"Key": "Name", "Value": "node-1"}]
    assert cleanup.tag_value(tags, "Name") == "node-1"
    assert cleanup.tag_value(tags, "missing") is None
    assert cleanup.tag_value(None, "Name") is None


def test_empty_account_is_all_clear(aws, capsys):
    assert cleanup.main([]) == 0
    assert "All clear" in capsys.readouterr().out


def test_running_karpenter_instance_is_reported_and_flagged(aws, capsys):
    ec2 = boto3.client("ec2", region_name="us-east-1")
    ec2.run_instances(
        ImageId="ami-12c6146b",
        MinCount=1,
        MaxCount=1,
        InstanceType="t3.medium",
        TagSpecifications=[
            {
                "ResourceType": "instance",
                "Tags": [{"Key": "karpenter.sh/nodepool", "Value": "node-pool-priority"}],
            }
        ],
    )
    assert cleanup.main([]) == 1
    out = capsys.readouterr().out
    assert "t3.medium" in out
    assert "launched by Karpenter" in out


def test_terminated_instance_is_not_reported(aws):
    ec2 = boto3.client("ec2", region_name="us-east-1")
    instance_id = ec2.run_instances(ImageId="ami-12c6146b", MinCount=1, MaxCount=1)["Instances"][0][
        "InstanceId"
    ]
    ec2.terminate_instances(InstanceIds=[instance_id])
    assert cleanup.find_ec2_instances(boto3.Session(region_name="us-east-1")) == []


def test_unattached_volume_is_reported(aws):
    ec2 = boto3.client("ec2", region_name="us-east-1")
    ec2.create_volume(AvailabilityZone="us-east-1a", Size=5)
    findings = cleanup.find_unattached_volumes(boto3.Session(region_name="us-east-1"))
    assert len(findings) == 1
    assert "5 GiB" in findings[0]


def test_unassociated_elastic_ip_is_reported(aws):
    ec2 = boto3.client("ec2", region_name="us-east-1")
    ec2.allocate_address(Domain="vpc")
    findings = cleanup.find_unassociated_addresses(boto3.Session(region_name="us-east-1"))
    assert len(findings) == 1


def test_eks_cluster_is_reported(aws):
    eks = boto3.client("eks", region_name="us-east-1")
    eks.create_cluster(
        name="eks-lab",
        roleArn="arn:aws:iam::123456789012:role/eks-role",
        resourcesVpcConfig={"subnetIds": []},
    )
    findings = cleanup.find_eks_clusters(boto3.Session(region_name="us-east-1"))
    assert findings == ["EKS cluster eks-lab (control plane ~$0.10/h)"]


def test_failed_check_gives_exit_code_2(aws, monkeypatch):
    def denied(session):
        raise ClientError({"Error": {"Code": "AccessDenied", "Message": "no"}}, "ListClusters")

    monkeypatch.setattr(cleanup, "CHECKS", [("EKS clusters", denied)])
    assert cleanup.main([]) == 2
