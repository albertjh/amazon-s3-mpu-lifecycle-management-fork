"""
@author: @healbert
@date: 2023-12-18
@updated: 2026-07-10

This script manages S3 bucket lifecycle rules, automating the application of specific configurations to S3 buckets.
It appends a rule that aborts incomplete multipart uploads after a configurable number of days to every bucket in
the account, without creating IAM roles or attaching policies.

Key behaviors:
- Buckets are enumerated with pagination so accounts with more than 10,000 buckets are fully covered.
- Bucket regions are read directly from the ListBuckets response (no per-bucket GetBucketLocation calls).
- Failures on an individual bucket are logged and skipped so a single error does not abort the whole run.
- Supports --dry-run, region/bucket filtering, and a configurable retention period.
"""
import argparse
import logging
import sys
from collections import defaultdict

import boto3
from botocore.client import BaseClient
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger("s3_lifecycle_rule_configurator")


def list_buckets(s3_client: BaseClient) -> dict[str, list[str]]:
    """
    Lists all buckets in the account, grouped by region.

    Uses the ListBuckets paginator so accounts with more than the default page size
    (10,000 buckets) are fully enumerated, and reads the region directly from the
    response (``BucketRegion``) rather than issuing a GetBucketLocation call per bucket.

    :param s3_client: The S3 client.
    :type s3_client: BaseClient
    :return: Mapping of region name to the list of bucket names in that region.
    :rtype: dict[str, list[str]]
    """
    buckets: dict[str, list[str]] = defaultdict(list)
    paginator = s3_client.get_paginator('list_buckets')
    for page in paginator.paginate():
        for bucket in page.get('Buckets', []):
            # BucketRegion is returned by ListBuckets; us-east-1 buckets may report
            # an empty value historically, so fall back to us-east-1.
            region = bucket.get('BucketRegion') or 'us-east-1'
            buckets[region].append(bucket['Name'])

    return dict(buckets)


def is_region_opt_in(account_client: BaseClient, region: str) -> bool:
    """
    Determine whether the given region is an opt-in region.

    Opt-in regions must be reached through a regional endpoint rather than the
    global one. Standard regions report ``ENABLED_BY_DEFAULT``.

    :param account_client: The Account API client.
    :type account_client: BaseClient
    :param region: The region to check.
    :type region: str
    :return: True if the region is opt-in, False otherwise.
    :rtype: bool
    """
    try:
        status = account_client.get_region_opt_status(RegionName=region).get('RegionOptStatus', 'ENABLED')
    except (ClientError, BotoCoreError) as e:
        # If we can't determine the status, assume opt-in and use a regional client
        # to be safe (a regional endpoint works for standard regions too).
        logger.warning("Could not determine opt-in status for region '%s': %s. Assuming opt-in.", region, e)
        return True
    return status != 'ENABLED_BY_DEFAULT'


def get_current_lifecycle(s3_client: BaseClient, bucket_name: str) -> list[dict]:
    """
    Gets the current lifecycle configuration for a bucket.

    :param s3_client: The S3 client.
    :type s3_client: BaseClient
    :param bucket_name: The name of the S3 bucket.
    :type bucket_name: str
    :return: Current lifecycle rules for the bucket (empty list if none configured).
    :rtype: list[dict]
    """
    try:
        current_lifecycle = s3_client.get_bucket_lifecycle_configuration(Bucket=bucket_name)
        return current_lifecycle.get('Rules', [])
    except ClientError as e:
        if e.response['Error']['Code'] == 'NoSuchLifecycleConfiguration':
            return []
        raise


def has_abort_mpu_rule(current_rules: list[dict]) -> bool:
    """
    Returns True if any existing rule already aborts incomplete multipart uploads.

    :param current_rules: Current lifecycle rules for the bucket.
    :type current_rules: list[dict]
    :rtype: bool
    """
    return any('AbortIncompleteMultipartUpload' in rule for rule in current_rules)


def append_lifecycle_rule(s3_client: BaseClient, bucket_name: str, current_rules: list[dict],
                          new_lifecycle_rule: dict, dry_run: bool = False) -> None:
    """
    Appends the new lifecycle rule to the bucket, preserving existing rules.

    :param s3_client: The S3 client.
    :type s3_client: BaseClient
    :param bucket_name: The name of the S3 bucket.
    :type bucket_name: str
    :param current_rules: Current lifecycle rules for the bucket. Not mutated.
    :type current_rules: list[dict]
    :param new_lifecycle_rule: The new lifecycle rule to append.
    :type new_lifecycle_rule: dict
    :param dry_run: If True, log the intended change without calling S3.
    :type dry_run: bool
    """
    if dry_run:
        logger.info("[dry-run] Would append rule '%s' to bucket '%s'.", new_lifecycle_rule['ID'], bucket_name)
        return

    # Build a new list rather than mutating the caller's rules in place.
    updated_rules = current_rules + [new_lifecycle_rule]
    s3_client.put_bucket_lifecycle_configuration(
        Bucket=bucket_name,
        LifecycleConfiguration={'Rules': updated_rules}
    )
    logger.info("Appended new lifecycle rule to bucket '%s'.", bucket_name)


def process_bucket(s3_client: BaseClient, bucket_name: str, new_lifecycle_rule: dict, dry_run: bool) -> None:
    """
    Evaluates a single bucket and appends the rule if no MPU-abort rule exists.

    :param s3_client: The S3 client for the bucket's region.
    :type s3_client: BaseClient
    :param bucket_name: The name of the S3 bucket.
    :type bucket_name: str
    :param new_lifecycle_rule: The rule to append when missing.
    :type new_lifecycle_rule: dict
    :param dry_run: If True, do not modify the bucket.
    :type dry_run: bool
    """
    current_rules = get_current_lifecycle(s3_client, bucket_name)
    if has_abort_mpu_rule(current_rules):
        logger.info("Bucket '%s' already has a policy to delete incomplete multipart uploads.", bucket_name)
        return
    append_lifecycle_rule(s3_client, bucket_name, current_rules, new_lifecycle_rule, dry_run=dry_run)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Append an 'abort incomplete multipart upload' lifecycle rule to S3 buckets."
    )
    parser.add_argument('--days', type=int, default=7,
                        help="Days after initiation to abort incomplete multipart uploads (default: 7).")
    parser.add_argument('--dry-run', action='store_true',
                        help="Report the changes that would be made without modifying any bucket.")
    parser.add_argument('--region', action='append', metavar='REGION',
                        help="Only process buckets in this region. Repeatable. Default: all regions.")
    parser.add_argument('--bucket', action='append', metavar='BUCKET',
                        help="Only process this bucket name. Repeatable. Default: all buckets.")
    parser.add_argument('--profile', help="AWS credentials profile to use.")
    parser.add_argument('--verbose', action='store_true', help="Enable debug logging.")
    args = parser.parse_args(argv)
    if args.days <= 0:
        parser.error("--days must be a positive integer.")
    return args


def main(argv: list[str] | None = None) -> int:
    """
    Orchestrates the setup of S3 bucket lifecycle rules.

    :return: Process exit code (0 on success, 1 if any bucket failed).
    :rtype: int
    """
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    session = boto3.Session(profile_name=args.profile) if args.profile else boto3.Session()
    global_s3_client = session.client('s3')
    account_client = session.client('account')

    new_lifecycle_rule = {
        "ID": f"delete-incomplete-mpu-{args.days}days",
        "Status": "Enabled",
        "Filter": {"Prefix": ""},
        "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": args.days},
    }

    if args.dry_run:
        logger.info("Running in dry-run mode; no buckets will be modified.")

    buckets_by_region = list_buckets(global_s3_client)

    region_filter = set(args.region) if args.region else None
    bucket_filter = set(args.bucket) if args.bucket else None

    failures = 0
    processed = 0
    for region, bucket_names in buckets_by_region.items():
        if region_filter and region not in region_filter:
            continue

        # Opt-in regions must be reached via a regional endpoint. The global client
        # handles standard regions, so reuse it there for efficiency.
        s3_client = global_s3_client
        if is_region_opt_in(account_client, region):
            s3_client = session.client('s3', region_name=region)

        for bucket_name in bucket_names:
            if bucket_filter and bucket_name not in bucket_filter:
                continue
            processed += 1
            try:
                process_bucket(s3_client, bucket_name, new_lifecycle_rule, dry_run=args.dry_run)
            except (ClientError, BotoCoreError) as e:
                failures += 1
                logger.error("Failed to process bucket '%s' (region %s): %s", bucket_name, region, e)

    logger.info("Processed %d bucket(s) with %d failure(s).", processed, failures)
    if failures:
        logger.warning("Script completed with errors.")
        return 1
    logger.info("Script completed successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
