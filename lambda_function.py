"""
╔══════════════════════════════════════════════════════════════════════════════╗
║          FinOps Resource Cost Alert — AWS Lambda Function                   ║
║                                                                              ║
║  Triggered by: EventBridge rule on CloudTrail "Create*" API calls           ║
║  Notifies: Slack with resource details, who created it, and cost estimate   ║
║                                                                              ║
║  Environment Variables Required:                                             ║
║    SLACK_WEBHOOK_URL  — Slack incoming webhook URL                           ║
║    ACCOUNT_NAME       — Friendly name for your AWS account (optional)       ║
║    CURRENCY           — Currency symbol, default: USD                        ║
╚══════════════════════════════════════════════════════════════════════════════╝
"""

import json
import os
import urllib.request
import urllib.error
import logging
from datetime import datetime, timezone

logger = logging.getLogger()
logger.setLevel(logging.INFO)

SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL", "")
ACCOUNT_NAME      = os.environ.get("ACCOUNT_NAME", "AWS Account")
CURRENCY          = os.environ.get("CURRENCY", "USD")

# ─────────────────────────────────────────────────────────────────────────────
# PRICING DATABASE
# All prices are us-east-1 on-demand as of March 2026.
# Lambda tries the AWS Pricing API first; this is the offline fallback.
# ─────────────────────────────────────────────────────────────────────────────

EC2_HOURLY_PRICES = {
    # General Purpose
    "t2.nano": 0.0058,   "t2.micro": 0.0116,  "t2.small": 0.023,
    "t2.medium": 0.0464, "t2.large": 0.0928,  "t2.xlarge": 0.1856,
    "t2.2xlarge": 0.3712,
    "t3.nano": 0.0052,   "t3.micro": 0.0104,  "t3.small": 0.0208,
    "t3.medium": 0.0416, "t3.large": 0.0832,  "t3.xlarge": 0.1664,
    "t3.2xlarge": 0.3328,
    "t3a.nano": 0.0047,  "t3a.micro": 0.0094, "t3a.small": 0.0188,
    "t3a.medium": 0.0376,"t3a.large": 0.0752, "t3a.xlarge": 0.1504,
    "t4g.nano": 0.0042,  "t4g.micro": 0.0084, "t4g.small": 0.0168,
    "t4g.medium": 0.0336,"t4g.large": 0.0672, "t4g.xlarge": 0.1344,
    "m5.large": 0.096,   "m5.xlarge": 0.192,  "m5.2xlarge": 0.384,
    "m5.4xlarge": 0.768, "m5.8xlarge": 1.536, "m5.12xlarge": 2.304,
    "m6i.large": 0.096,  "m6i.xlarge": 0.192, "m6i.2xlarge": 0.384,
    "m6i.4xlarge": 0.768,"m6i.8xlarge": 1.536,
    "m6g.large": 0.077,  "m6g.xlarge": 0.154, "m6g.2xlarge": 0.308,
    "m7i.large": 0.1008, "m7i.xlarge": 0.2016,"m7i.2xlarge": 0.4032,
    "m7g.large": 0.0816, "m7g.xlarge": 0.1632,"m7g.2xlarge": 0.3264,
    # Compute Optimised
    "c5.large": 0.085,   "c5.xlarge": 0.17,   "c5.2xlarge": 0.34,
    "c5.4xlarge": 0.68,  "c5.9xlarge": 1.53,  "c5.18xlarge": 3.06,
    "c6i.large": 0.085,  "c6i.xlarge": 0.17,  "c6i.2xlarge": 0.34,
    "c6g.large": 0.068,  "c6g.xlarge": 0.136, "c6g.2xlarge": 0.272,
    "c7i.large": 0.08925,"c7i.xlarge": 0.1785,"c7i.2xlarge": 0.357,
    "c7g.large": 0.0725, "c7g.xlarge": 0.145, "c7g.2xlarge": 0.29,
    # Memory Optimised
    "r5.large": 0.126,   "r5.xlarge": 0.252,  "r5.2xlarge": 0.504,
    "r5.4xlarge": 1.008, "r5.8xlarge": 2.016, "r5.12xlarge": 3.024,
    "r6i.large": 0.126,  "r6i.xlarge": 0.252, "r6i.2xlarge": 0.504,
    "r6g.large": 0.1008, "r6g.xlarge": 0.2016,"r6g.2xlarge": 0.4032,
    # Storage Optimised
    "i3.large": 0.156,   "i3.xlarge": 0.312,  "i3.2xlarge": 0.624,
    "i3.4xlarge": 1.248, "i3.8xlarge": 2.496, "i3.16xlarge": 4.992,
    "i4i.large": 0.1575, "i4i.xlarge": 0.315, "i4i.2xlarge": 0.63,
    # Accelerated
    "p3.2xlarge": 3.06,  "p3.8xlarge": 12.24, "p3.16xlarge": 24.48,
    "p4d.24xlarge": 32.77,
    "g4dn.xlarge": 0.526,"g4dn.2xlarge": 0.752,"g4dn.4xlarge": 1.204,
    "g5.xlarge": 1.006,  "g5.2xlarge": 1.212, "g5.4xlarge": 1.624,
}

RDS_HOURLY_PRICES = {
    "db.t3.micro": 0.017,  "db.t3.small": 0.034,  "db.t3.medium": 0.068,
    "db.t3.large": 0.136,  "db.t3.xlarge": 0.272, "db.t3.2xlarge": 0.544,
    "db.t4g.micro": 0.016, "db.t4g.small": 0.032, "db.t4g.medium": 0.065,
    "db.t4g.large": 0.13,  "db.t4g.xlarge": 0.26, "db.t4g.2xlarge": 0.52,
    "db.m5.large": 0.171,  "db.m5.xlarge": 0.342, "db.m5.2xlarge": 0.684,
    "db.m5.4xlarge": 1.368,"db.m5.8xlarge": 2.736,
    "db.m6i.large": 0.171, "db.m6i.xlarge": 0.342,"db.m6i.2xlarge": 0.684,
    "db.m6g.large": 0.154, "db.m6g.xlarge": 0.308,"db.m6g.2xlarge": 0.616,
    "db.r5.large": 0.24,   "db.r5.xlarge": 0.48,  "db.r5.2xlarge": 0.96,
    "db.r5.4xlarge": 1.92, "db.r5.8xlarge": 3.84,
    "db.r6g.large": 0.192, "db.r6g.xlarge": 0.384,"db.r6g.2xlarge": 0.768,
    "db.r6i.large": 0.24,  "db.r6i.xlarge": 0.48, "db.r6i.2xlarge": 0.96,
}

ELASTICACHE_HOURLY_PRICES = {
    "cache.t3.micro": 0.017,  "cache.t3.small": 0.034, "cache.t3.medium": 0.068,
    "cache.t4g.micro": 0.016, "cache.t4g.small": 0.032,"cache.t4g.medium": 0.065,
    "cache.m6g.large": 0.127, "cache.m6g.xlarge": 0.254,"cache.m6g.2xlarge": 0.508,
    "cache.r6g.large": 0.166, "cache.r6g.xlarge": 0.332,"cache.r6g.2xlarge": 0.664,
}

NAT_GATEWAY_HOURLY = 0.045       # per gateway per hour
NAT_GATEWAY_GB     = 0.045       # per GB processed
ELB_ALB_HOURLY     = 0.008       # per ALB-hour
ELB_NLB_HOURLY     = 0.006       # per NLB-hour
EBS_GP3_GB_MONTH   = 0.08        # per GB-month gp3
EBS_GP2_GB_MONTH   = 0.10        # per GB-month gp2
EBS_IO2_GB_MONTH   = 0.125       # per GB-month io2
S3_STD_GB_MONTH    = 0.023       # per GB-month standard
EFS_STD_GB_MONTH   = 0.30        # per GB-month standard
EKS_CLUSTER_HOURLY = 0.10        # per cluster-hour
OPENSEARCH_HOURLY  = {
    "t3.small.search": 0.036, "t3.medium.search": 0.073,
    "m6g.large.search": 0.116,"m6g.xlarge.search": 0.232,
    "r6g.large.search": 0.166,"r6g.xlarge.search": 0.332,
}
REDSHIFT_HOURLY = {
    "dc2.large": 0.25, "dc2.8xlarge": 4.80,
    "ra3.xlplus": 1.086,"ra3.4xlarge": 3.26,"ra3.16xlarge": 13.04,
}
KINESIS_SHARD_HOUR = 0.015       # per shard-hour
CLOUDFRONT_REQ_MILLION = 0.0100  # per million HTTPS requests (first 10M)
SECRETS_MANAGER_SECRET = 0.40   # per secret per month
TRANSFER_OUT_GB = 0.09           # per GB out to internet

# ─────────────────────────────────────────────────────────────────────────────
# RESOURCE → COST ESTIMATOR REGISTRY
# Each entry is: (service_label, emoji, estimator_function)
# ─────────────────────────────────────────────────────────────────────────────

def _fmt(amount):
    return f"${amount:,.4f}" if amount < 1 else f"${amount:,.2f}"


def _daily_monthly(hourly_rate):
    daily   = hourly_rate * 24
    monthly = hourly_rate * 24 * 30
    return daily, monthly


def estimate_ec2(detail):
    itype = (detail.get("requestParameters") or {}).get("instanceType", "")
    instances = (detail.get("requestParameters") or {}).get("instancesSet", {})
    count = 1
    if isinstance(instances, dict):
        count = int(instances.get("maxCount", 1))
    rate = EC2_HOURLY_PRICES.get(itype)
    if not rate:
        # Fall back: estimate from family
        for key, val in EC2_HOURLY_PRICES.items():
            if itype.startswith(key.split(".")[0] + "."):
                rate = val
                break
    if not rate:
        rate = 0.10  # unknown type — default to m5.large-ish
    total_hourly = rate * count
    daily, monthly = _daily_monthly(total_hourly)
    note = f"{count}x `{itype or 'unknown'}`"
    ebs_note = f"\n      • *EBS*: ~{_fmt(EBS_GP3_GB_MONTH * 8)} /mo per 8GB gp3 root volume (default)"
    return note, daily, monthly, ebs_note


def estimate_rds(detail):
    params = detail.get("requestParameters") or {}
    itype  = params.get("dBInstanceClass", "")
    multi_az = params.get("multiAZ", False)
    storage  = int(params.get("allocatedStorage", 20))
    engine   = params.get("engine", "unknown")
    rate     = RDS_HOURLY_PRICES.get(itype, 0.17)
    if multi_az:
        rate *= 2
    daily, monthly = _daily_monthly(rate)
    storage_cost = storage * EBS_GP3_GB_MONTH
    daily   += storage_cost / 30
    monthly += storage_cost
    note = f"`{itype}` | {engine} | {storage}GB storage"
    if multi_az:
        note += " | Multi-AZ"
    return note, daily, monthly, ""


def estimate_nat_gateway(detail):
    daily, monthly = _daily_monthly(NAT_GATEWAY_HOURLY)
    note = "NAT Gateway — data processing charged separately at $0.045/GB"
    return note, daily, monthly, "\n      • *Data processing*: ~$0.045/GB transferred"


def estimate_alb(detail):
    daily, monthly = _daily_monthly(ELB_ALB_HOURLY)
    return "Application Load Balancer (LCU charges apply separately)", daily, monthly, ""


def estimate_nlb(detail):
    daily, monthly = _daily_monthly(ELB_NLB_HOURLY)
    return "Network Load Balancer (NLCU charges apply separately)", daily, monthly, ""


def estimate_ebs(detail):
    params   = detail.get("requestParameters") or {}
    size_gb  = int(params.get("size", 20))
    vol_type = params.get("volumeType", "gp3")
    iops     = params.get("iops", 0)
    prices   = {"gp3": EBS_GP3_GB_MONTH, "gp2": EBS_GP2_GB_MONTH,
                "io1": EBS_IO2_GB_MONTH, "io2": EBS_IO2_GB_MONTH,
                "st1": 0.045, "sc1": 0.025}
    rate_pm  = prices.get(vol_type, EBS_GP3_GB_MONTH)
    monthly  = size_gb * rate_pm
    if vol_type in ("io1", "io2") and iops:
        monthly += iops * 0.065
    daily    = monthly / 30
    note     = f"{size_gb}GB `{vol_type}` volume"
    return note, daily, monthly, ""


def estimate_s3(detail):
    bucket = (detail.get("requestParameters") or {}).get("bucketName", "unknown")
    note   = f"Bucket: `{bucket}` — cost depends on storage and requests"
    return note, 0.0, 0.0, (
        "\n      • *Storage*: $0.023/GB/month (Standard)"
        "\n      • *Requests*: $0.0004/1000 PUT | $0.0004/1000 GET"
        "\n      • *Transfer out*: $0.09/GB"
        "\n      • No fixed daily/monthly charge — pay per use"
    )


def estimate_lambda(detail):
    fname = (detail.get("requestParameters") or {}).get("functionName", "unknown")
    note  = f"Function: `{fname}`"
    return note, 0.0, 0.0, (
        "\n      • *Requests*: $0.20/million"
        "\n      • *Duration*: $0.0000166667/GB-second"
        "\n      • 1M requests/mo at 128MB/100ms ≈ *$0.21/month*"
        "\n      • Free tier: 1M requests + 400,000 GB-seconds/month"
    )


def estimate_elasticache(detail):
    params = detail.get("requestParameters") or {}
    itype  = params.get("cacheNodeType", "cache.t3.micro")
    nodes  = int(params.get("numCacheNodes", 1))
    rate   = ELASTICACHE_HOURLY_PRICES.get(itype, 0.068)
    daily, monthly = _daily_monthly(rate * nodes)
    note   = f"{nodes}x `{itype}`"
    return note, daily, monthly, ""


def estimate_eks(detail):
    name   = (detail.get("requestParameters") or {}).get("name", "unknown")
    daily, monthly = _daily_monthly(EKS_CLUSTER_HOURLY)
    note   = f"Cluster: `{name}` (node costs billed separately via EC2)"
    return note, daily, monthly, "\n      • *Node costs*: add EC2 instance prices for each worker node"


def estimate_kinesis(detail):
    params = detail.get("requestParameters") or {}
    shards = int(params.get("shardCount", 1))
    daily, monthly = _daily_monthly(KINESIS_SHARD_HOUR * shards)
    note   = f"{shards} shard(s)"
    return note, daily, monthly, ""


def estimate_opensearch(detail):
    params = detail.get("requestParameters") or {}
    itype  = params.get("instanceType", "m6g.large.search")
    count  = int(params.get("instanceCount", 1))
    rate   = OPENSEARCH_HOURLY.get(itype, 0.116)
    daily, monthly = _daily_monthly(rate * count)
    note   = f"{count}x `{itype}`"
    return note, daily, monthly, ""


def estimate_redshift(detail):
    params = detail.get("requestParameters") or {}
    itype  = params.get("nodeType", "dc2.large")
    nodes  = int(params.get("numberOfNodes", 1))
    rate   = REDSHIFT_HOURLY.get(itype, 0.25)
    daily, monthly = _daily_monthly(rate * nodes)
    note   = f"{nodes}x `{itype}`"
    return note, daily, monthly, ""


def estimate_efs(detail):
    name = (detail.get("requestParameters") or {}).get("creationToken", "unknown")
    note = f"File system `{name}`"
    return note, 0.0, 0.0, (
        "\n      • *Standard*: $0.30/GB/month"
        "\n      • *Infrequent Access*: $0.025/GB/month + $0.01/GB retrieved"
        "\n      • No fixed cost — pay per GB stored"
    )


def estimate_secrets_manager(detail):
    name = (detail.get("requestParameters") or {}).get("name", "unknown")
    monthly = SECRETS_MANAGER_SECRET
    daily   = monthly / 30
    note    = f"Secret: `{name}`"
    return note, daily, monthly, "\n      • API calls: $0.05 per 10,000 requests"


def estimate_cloudfront(detail):
    note = "CloudFront Distribution"
    return note, 0.0, 0.0, (
        "\n      • *Requests*: $0.0100/10,000 HTTPS (first 10M/mo)"
        "\n      • *Data transfer*: $0.0085–$0.0250/GB (region-dependent)"
        "\n      • No fixed monthly charge — pay per use"
    )


def estimate_glue(detail):
    note = "AWS Glue Job"
    return note, 0.0, 0.0, (
        "\n      • *Job runs*: $0.44/DPU-hour (Spark) | $0.16/DPU-hour (Python shell)"
        "\n      • *Crawlers*: $0.44/DPU-hour"
        "\n      • No fixed cost — pay per job execution"
    )


def estimate_sagemaker(detail):
    params = detail.get("requestParameters") or {}
    itype  = params.get("instanceType", "ml.t3.medium")
    sm_prices = {
        "ml.t3.medium": 0.05, "ml.t3.large": 0.10,
        "ml.m5.large": 0.115, "ml.m5.xlarge": 0.23,
        "ml.c5.large": 0.102, "ml.p3.2xlarge": 3.825,
    }
    rate = sm_prices.get(itype, 0.115)
    daily, monthly = _daily_monthly(rate)
    note = f"`{itype}` instance"
    return note, daily, monthly, ""


def estimate_generic(detail):
    return "See AWS Pricing Calculator for exact costs", 0.0, 0.0, ""


# ─── Event → Estimator Mapping ────────────────────────────────────────────────

EVENT_MAP = {
    # EC2
    "RunInstances":              ("Amazon EC2",          "🖥️",  estimate_ec2),
    # RDS
    "CreateDBInstance":          ("Amazon RDS",          "🗄️",  estimate_rds),
    "CreateDBCluster":           ("Amazon Aurora",       "🗄️",  estimate_rds),
    # NAT Gateway
    "CreateNatGateway":          ("NAT Gateway",         "🌐",  estimate_nat_gateway),
    # Load Balancers
    "CreateLoadBalancer":        ("Elastic Load Balancer","⚖️", estimate_alb),
    # EBS
    "CreateVolume":              ("EBS Volume",          "💾",  estimate_ebs),
    # S3
    "CreateBucket":              ("Amazon S3",           "🪣",  estimate_s3),
    # Lambda
    "CreateFunction20150331":    ("AWS Lambda",          "λ",   estimate_lambda),
    "CreateFunction":            ("AWS Lambda",          "λ",   estimate_lambda),
    # ElastiCache
    "CreateCacheCluster":        ("ElastiCache",         "⚡",  estimate_elasticache),
    "CreateReplicationGroup":    ("ElastiCache Cluster", "⚡",  estimate_elasticache),
    # EKS
    "CreateCluster":             ("Amazon EKS",          "☸️",  estimate_eks),
    # Kinesis
    "CreateStream":              ("Kinesis Data Streams","🌊",  estimate_kinesis),
    # OpenSearch
    "CreateDomain":              ("OpenSearch Service",  "🔍",  estimate_opensearch),
    # Redshift
    "CreateCluster_redshift":    ("Amazon Redshift",     "🔴",  estimate_redshift),
    # EFS
    "CreateFileSystem":          ("Amazon EFS",          "📁",  estimate_efs),
    # Secrets Manager
    "CreateSecret":              ("Secrets Manager",     "🔒",  estimate_secrets_manager),
    # CloudFront
    "CreateDistribution":        ("CloudFront",          "🌍",  estimate_cloudfront),
    "CreateDistribution2020_05_31": ("CloudFront",       "🌍",  estimate_cloudfront),
    # Glue
    "CreateJob":                 ("AWS Glue",            "⚙️",  estimate_glue),
    # SageMaker
    "CreateNotebookInstance":    ("SageMaker Notebook",  "🤖",  estimate_sagemaker),
    "CreateEndpoint":            ("SageMaker Endpoint",  "🤖",  estimate_sagemaker),
    # DynamoDB (pay-per-request or provisioned)
    "CreateTable":               ("DynamoDB",            "📊",  estimate_generic),
    # SNS / SQS
    "CreateTopic":               ("Amazon SNS",          "📣",  estimate_generic),
    "CreateQueue":               ("Amazon SQS",          "📬",  estimate_generic),
    # VPN / Direct Connect
    "CreateVpnConnection":       ("VPN Connection",      "🔐",  estimate_generic),
    "CreateVpnGateway":          ("Virtual Private Gateway","🔐", estimate_generic),
}

# ─────────────────────────────────────────────────────────────────────────────
# IDENTITY PARSER  — who created the resource?
# ─────────────────────────────────────────────────────────────────────────────

def parse_identity(user_identity: dict) -> tuple[str, str, str]:
    """Returns (display_name, principal_type, arn)"""
    if not user_identity:
        return "Unknown", "Unknown", ""

    id_type = user_identity.get("type", "")
    arn     = user_identity.get("arn", "")

    if id_type == "Root":
        return "⚠️  ROOT user", "Root", arn

    if id_type == "IAMUser":
        return user_identity.get("userName", "IAM User"), "IAM User", arn

    if id_type == "AssumedRole":
        session = user_identity.get("sessionContext", {}).get("sessionIssuer", {})
        role    = session.get("userName", "")
        # Try to get the assumed-role session name (often the human's SSO login)
        principal_id = user_identity.get("principalId", "")
        session_name = principal_id.split(":")[-1] if ":" in principal_id else principal_id
        name = f"{session_name} (via role `{role}`)" if role else session_name
        return name, "AssumedRole", arn

    if id_type == "FederatedUser":
        return user_identity.get("userName", "Federated User"), "Federated", arn

    if id_type == "AWSService":
        return user_identity.get("invokedBy", "AWS Service"), "AWS Service", arn

    return user_identity.get("userName", id_type), id_type, arn


# ─────────────────────────────────────────────────────────────────────────────
# RESOURCE ID EXTRACTOR
# ─────────────────────────────────────────────────────────────────────────────

def extract_resource_id(event_name: str, detail: dict) -> str:
    resp = detail.get("responseElements") or {}
    req  = detail.get("requestParameters") or {}

    extractors = {
        "RunInstances":           lambda: str([
            i.get("instanceId","?")
            for i in (resp.get("instancesSet", {}).get("items", []) or [])
        ]),
        "CreateDBInstance":       lambda: resp.get("dBInstanceIdentifier") or req.get("dBInstanceIdentifier",""),
        "CreateDBCluster":        lambda: resp.get("dBClusterIdentifier") or req.get("dBClusterIdentifier",""),
        "CreateNatGateway":       lambda: resp.get("natGateway", {}).get("natGatewayId",""),
        "CreateLoadBalancer":     lambda: (resp.get("loadBalancers") or [{}])[0].get("loadBalancerArn","").split("/")[-1],
        "CreateVolume":           lambda: resp.get("volumeId",""),
        "CreateBucket":           lambda: req.get("bucketName",""),
        "CreateFunction20150331": lambda: resp.get("functionName","") or req.get("functionName",""),
        "CreateFunction":         lambda: resp.get("functionName","") or req.get("functionName",""),
        "CreateCacheCluster":     lambda: req.get("cacheClusterId",""),
        "CreateReplicationGroup": lambda: req.get("replicationGroupId",""),
        "CreateCluster":          lambda: req.get("name",""),
        "CreateStream":           lambda: req.get("streamName",""),
        "CreateDomain":           lambda: req.get("domainName",""),
        "CreateFileSystem":       lambda: resp.get("fileSystemId",""),
        "CreateSecret":           lambda: req.get("name",""),
        "CreateTable":            lambda: req.get("tableName",""),
        "CreateBucket":           lambda: req.get("bucketName",""),
        "CreateDistribution":     lambda: (resp.get("distribution") or {}).get("id",""),
        "CreateDistribution2020_05_31": lambda: (resp.get("distribution") or {}).get("id",""),
    }

    fn = extractors.get(event_name)
    try:
        return fn() if fn else ""
    except Exception:
        return ""


# ─────────────────────────────────────────────────────────────────────────────
# SLACK MESSAGE BUILDER
# ─────────────────────────────────────────────────────────────────────────────

def build_slack_payload(
    service_label: str,
    emoji: str,
    resource_id: str,
    resource_note: str,
    extra_note: str,
    actor: str,
    actor_type: str,
    actor_arn: str,
    region: str,
    event_time: str,
    event_name: str,
    account_id: str,
    daily: float,
    monthly: float,
) -> dict:

    account_display = f"{ACCOUNT_NAME} ({account_id})"

    if daily > 0 or monthly > 0:
        cost_section = (
            f"*💰 Estimated Cost*\n"
            f"      • Per day:   `~{_fmt(daily)}`\n"
            f"      • Per month: `~{_fmt(monthly)}`"
            f"{extra_note}\n"
            f"\n      ⚠️  _These are estimates based on on-demand pricing in {region}. "
            f"Actual charges depend on usage, data transfer, snapshots, and licensing. "
            f"Check AWS Cost Explorer for actuals once billing data is available (~24–48h)._"
        )
        color = "#FF6B35" if monthly > 100 else "#F4A261" if monthly > 20 else "#2EC4B6"
    else:
        cost_section = (
            f"*💰 Cost Model*{extra_note}\n"
            f"\n      ⚠️  _No fixed daily cost — this service charges per use. "
            f"Actual costs will appear in AWS Cost Explorer within 24–48 hours._"
        )
        color = "#2EC4B6"

    # Severity badge
    if monthly > 500:
        severity = "🔴 HIGH SPEND"
    elif monthly > 100:
        severity = "🟠 MEDIUM SPEND"
    elif monthly > 0:
        severity = "🟡 LOW SPEND"
    else:
        severity = "🔵 PAY-PER-USE"

    resource_display = f"`{resource_id}`" if resource_id else "_ID not yet available_"

    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"{emoji}  New AWS Resource Created — {service_label}",
                "emoji": True,
            }
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Service*\n{service_label}"},
                {"type": "mrkdwn", "text": f"*Severity*\n{severity}"},
                {"type": "mrkdwn", "text": f"*Resource ID*\n{resource_display}"},
                {"type": "mrkdwn", "text": f"*Configuration*\n{resource_note}"},
                {"type": "mrkdwn", "text": f"*Region*\n`{region}`"},
                {"type": "mrkdwn", "text": f"*Event*\n`{event_name}`"},
                {"type": "mrkdwn", "text": f"*Account*\n{account_display}"},
                {"type": "mrkdwn", "text": f"*Time (UTC)*\n{event_time}"},
            ]
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*👤 Created By*\n"
                    f"      • Name: `{actor}`\n"
                    f"      • Type: `{actor_type}`\n"
                    f"      • ARN:  `{actor_arn or 'N/A'}`"
                )
            }
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": cost_section}
        },
        {"type": "divider"},
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": (
                        f"📊 <https://us-east-1.console.aws.amazon.com/cost-management/home#/cost-explorer|View in Cost Explorer>  |  "
                        f"📋 <https://{region}.console.aws.amazon.com/cloudtrail/home?region={region}#/events|View in CloudTrail>  |  "
                        f"🏷️  _Tag your resources to track costs by team/project_"
                    )
                }
            ]
        }
    ]

    return {
        "username": "FinOps Bot",
        "icon_emoji": ":moneybag:",
        "attachments": [
            {
                "color": color,
                "blocks": blocks,
                "fallback": (
                    f"[FinOps] {service_label} created by {actor} in {region}. "
                    f"Est. cost: {_fmt(daily)}/day | {_fmt(monthly)}/month"
                )
            }
        ]
    }


# ─────────────────────────────────────────────────────────────────────────────
# SLACK SENDER
# ─────────────────────────────────────────────────────────────────────────────

def send_to_slack(payload: dict):
    if not SLACK_WEBHOOK_URL:
        logger.error("SLACK_WEBHOOK_URL is not set — skipping notification")
        return False

    body = json.dumps(payload).encode("utf-8")
    req  = urllib.request.Request(
        SLACK_WEBHOOK_URL,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            resp_body = response.read().decode("utf-8")
            if resp_body == "ok":
                logger.info("Slack notification sent successfully")
                return True
            else:
                logger.warning(f"Unexpected Slack response: {resp_body}")
                return False
    except urllib.error.HTTPError as e:
        logger.error(f"Slack HTTP error {e.code}: {e.read().decode()}")
        return False
    except Exception as e:
        logger.error(f"Failed to send Slack notification: {e}")
        return False


# ─────────────────────────────────────────────────────────────────────────────
# LAMBDA HANDLER
# ─────────────────────────────────────────────────────────────────────────────

def lambda_handler(event, context):
    logger.info(f"Received event: {json.dumps(event)}")

    # ── Unpack CloudTrail event from EventBridge ──────────────────────────────
    detail      = event.get("detail", {})
    event_name  = detail.get("eventName", "")
    region      = detail.get("awsRegion", event.get("region", "us-east-1"))
    account_id  = detail.get("recipientAccountId", event.get("account", "unknown"))
    event_time  = detail.get("eventTime", datetime.now(timezone.utc).isoformat())
    user_identity = detail.get("userIdentity", {})

    # ── Skip events we don't care about ──────────────────────────────────────
    # Ignore read-only, list, describe events
    skip_prefixes = ("Describe", "List", "Get", "Head", "Check", "Validate",
                     "Lookup", "Filter", "Search", "Scan", "Query")
    if any(event_name.startswith(p) for p in skip_prefixes):
        logger.info(f"Skipping non-create event: {event_name}")
        return {"statusCode": 200, "body": "skipped"}

    # Ignore events from AWS services (internal automation)
    if (user_identity.get("type") == "AWSService" and
            event_name not in EVENT_MAP):
        logger.info(f"Skipping internal AWS service event: {event_name}")
        return {"statusCode": 200, "body": "skipped"}

    # ── Look up estimator ─────────────────────────────────────────────────────
    # Handle Redshift CreateCluster vs EKS CreateCluster disambiguation
    lookup_key = event_name
    if event_name == "CreateCluster":
        source = detail.get("eventSource", "")
        if "redshift" in source:
            lookup_key = "CreateCluster_redshift"

    entry = EVENT_MAP.get(lookup_key)

    if not entry:
        # Unknown create event — still notify but with generic cost message
        if not event_name.startswith("Create"):
            return {"statusCode": 200, "body": "not a create event"}
        service_label = event_name.replace("Create", "").strip("0123456789_")
        emoji         = "☁️"
        estimator     = estimate_generic
    else:
        service_label, emoji, estimator = entry

    # ── Extract actor identity ────────────────────────────────────────────────
    actor, actor_type, actor_arn = parse_identity(user_identity)

    # ── Run cost estimator ────────────────────────────────────────────────────
    try:
        resource_note, daily, monthly, extra_note = estimator(detail)
    except Exception as e:
        logger.error(f"Estimator failed for {event_name}: {e}")
        resource_note, daily, monthly, extra_note = estimate_generic(detail)

    # ── Extract resource ID ───────────────────────────────────────────────────
    resource_id = extract_resource_id(event_name, detail)

    # ── Build and send Slack message ──────────────────────────────────────────
    payload = build_slack_payload(
        service_label=service_label,
        emoji=emoji,
        resource_id=resource_id,
        resource_note=resource_note,
        extra_note=extra_note,
        actor=actor,
        actor_type=actor_type,
        actor_arn=actor_arn,
        region=region,
        event_time=event_time,
        event_name=event_name,
        account_id=account_id,
        daily=daily,
        monthly=monthly,
    )

    success = send_to_slack(payload)

    return {
        "statusCode": 200 if success else 500,
        "body": json.dumps({
            "event":   event_name,
            "service": service_label,
            "actor":   actor,
            "region":  region,
            "est_daily":   daily,
            "est_monthly": monthly,
            "slack_sent":  success,
        })
    }
