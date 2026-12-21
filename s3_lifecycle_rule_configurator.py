"""
@author: @healbert
@date: 2023-12-18

This script manages S3 bucket lifecycle rules, automating the application of specific configurations to S3 buckets.
It appends a rule that aborts incomplete multipart uploads to every bucket in the account that is not already
covered by an equivalent rule, without creating IAM roles or attaching policies.

Run with --dry-run first to review the changes that would be applied.
"""
import argparse
import sys

import boto3
from botocore.exceptions import ClientError

# Buckets created before 2006 in eu-west-1 may report the legacy 'EU' location constraint
LEGACY_LOCATIONS = {None: 'us-east-1', '': 'us-east-1', 'EU': 'eu-west-1'}


def normalize_region(location: str | None) -> str:
    """
    Converts an S3 location constraint into a region name.

    :param location: The location constraint or bucket region reported by S3.
    :return: The region name.
    """
    return LEGACY_LOCATIONS.get(location, location)


def list_buckets(s3_client) -> dict[str, list[str]]:
    """
    Lists all buckets in the account, grouped by region.

    :param s3_client: The S3 client.
    :return: Dictionary mapping each region to the names of the buckets in it.
    """
    buckets: dict[str, list[str]] = {}
    for page in s3_client.get_paginator('list_buckets').paginate():
        for bucket in page['Buckets']:
            name = bucket['Name']
            # ListBuckets returns BucketRegion since 2024; fall back to GetBucketLocation otherwise
            region = bucket.get('BucketRegion') or s3_client.get_bucket_location(Bucket=name)['LocationConstraint']
            buckets.setdefault(normalize_region(region), []).append(name)
    return buckets


def get_current_lifecycle(s3_client, bucket_name: str) -> tuple[list[dict], str | None]:
    """
    Gets the current lifecycle configuration for a bucket.

    :param s3_client: The S3 client for the bucket's region.
    :param bucket_name: The name of the S3 bucket.
    :return: The current lifecycle rules and the TransitionDefaultMinimumObjectSize setting (None if not set).
    """
    try:
        current_lifecycle = s3_client.get_bucket_lifecycle_configuration(Bucket=bucket_name)
    except ClientError as e:
        if e.response['Error']['Code'] == 'NoSuchLifecycleConfiguration':
            return [], None
        raise
    return current_lifecycle.get('Rules', []), current_lifecycle.get('TransitionDefaultMinimumObjectSize')


def applies_to_whole_bucket(rule: dict) -> bool:
    """
    Determines whether a lifecycle rule applies to every object in the bucket.

    :param rule: The lifecycle rule.
    :return: True if the rule has no prefix, tag or size filter.
    """
    if 'Filter' in rule:
        return rule['Filter'] in ({}, {'Prefix': ''})
    # Legacy rules use a top-level Prefix instead of a Filter
    return rule.get('Prefix', '') == ''


def has_effective_mpu_rule(rules: list[dict]) -> bool:
    """
    Determines whether the bucket already aborts incomplete multipart uploads for all of its objects.

    :param rules: Current lifecycle rules for the bucket.
    :return: True if an enabled, bucket-wide AbortIncompleteMultipartUpload rule exists.
    """
    return any(
        'AbortIncompleteMultipartUpload' in rule and rule.get('Status') == 'Enabled' and applies_to_whole_bucket(rule)
        for rule in rules
    )


def configure_bucket(s3_client, bucket_name: str, new_lifecycle_rule: dict, dry_run: bool) -> str:
    """
    Appends the lifecycle rule to the bucket unless an equivalent rule is already in place.

    :param s3_client: The S3 client for the bucket's region.
    :param bucket_name: The name of the S3 bucket.
    :param new_lifecycle_rule: The lifecycle rule to append.
    :param dry_run: If True, report the change without applying it.
    :return: The outcome: 'skipped' or 'updated'.
    """
    current_rules, min_object_size = get_current_lifecycle(s3_client, bucket_name)

    if has_effective_mpu_rule(current_rules):
        print(f"Bucket '{bucket_name}' already has a policy to delete incomplete multipart uploads.")
        return 'skipped'
    if any(rule.get('ID') == new_lifecycle_rule['ID'] for rule in current_rules):
        print(f"Bucket '{bucket_name}' has a rule with ID '{new_lifecycle_rule['ID']}' that is disabled or "
              f"filtered. Review it manually. No action taken.")
        return 'skipped'

    if dry_run:
        print(f"[dry-run] Would append new lifecycle rule to bucket '{bucket_name}'")
        return 'updated'

    request = {'Bucket': bucket_name, 'LifecycleConfiguration': {'Rules': current_rules + [new_lifecycle_rule]}}
    # Omitting this setting resets it to the S3 default, so preserve the bucket's current value
    if min_object_size:
        request['TransitionDefaultMinimumObjectSize'] = min_object_size
    s3_client.put_bucket_lifecycle_configuration(**request)
    print(f"Appended new lifecycle rule to bucket '{bucket_name}'")
    return 'updated'


def parse_args(argv=None) -> argparse.Namespace:
    """
    Parses the command line arguments.
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--dry-run', action='store_true', help='Report the changes without applying them.')
    parser.add_argument('--days', type=int, default=7,
                        help='Days after initiation to abort incomplete multipart uploads (default: 7).')
    return parser.parse_args(argv)


def main(argv=None) -> int:
    """
    Orchestrates the setup of S3 bucket lifecycle rules.

    :return: Process exit code: 0 on success, 1 if any bucket failed.
    """
    args = parse_args(argv)
    if args.days < 1:
        sys.exit('--days must be 1 or greater')

    new_lifecycle_rule = {
        "ID": f"delete-incomplete-mpu-{args.days}days",
        "Status": "Enabled",
        "Filter": {"Prefix": ""},
        "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": args.days}
    }
    buckets = list_buckets(boto3.client('s3', region_name='us-east-1'))

    results = {'updated': 0, 'skipped': 0, 'failed': 0}
    for region, bucket_names in buckets.items():
        # A regional client avoids cross-region redirects and works for opt-in regions
        s3_client = boto3.client('s3', region_name=region)
        for bucket_name in bucket_names:
            try:
                results[configure_bucket(s3_client, bucket_name, new_lifecycle_rule, args.dry_run)] += 1
            except ClientError as e:
                results['failed'] += 1
                print(f"Failed to configure bucket '{bucket_name}': {e.response['Error']['Code']}", file=sys.stderr)

    updated_label = 'would be updated' if args.dry_run else 'updated'
    print(f"Script completed: {results['updated']} {updated_label}, {results['skipped']} skipped, "
          f"{results['failed']} failed.")
    return 1 if results['failed'] else 0


if __name__ == "__main__":
    sys.exit(main())
