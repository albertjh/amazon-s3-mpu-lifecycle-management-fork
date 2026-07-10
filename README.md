# S3 Bucket Lifecycle Rule Configurator

This sample code Python script enables the automation of S3 bucket lifecycle rule configurations, particularly focusing on the automatic deletion of incomplete multipart uploads after a specified period. 

## Overview

The script streamlines the process of managing S3 bucket lifecycle rules without creating IAM roles or attaching policies. It iterates through the existing buckets in the specified AWS account, appends a defined lifecycle rule to each bucket, and ensures the application of specific configurations for managing incomplete multipart uploads.

The script enumerates buckets with pagination (so accounts with more than 10,000 buckets are fully covered) and reads each bucket's region directly from the `ListBuckets` response, avoiding a per-bucket `GetBucketLocation` call. Failures on an individual bucket are logged and skipped so a single error does not abort the whole run.

## Features

- Automates the addition of lifecycle rules to existing S3 buckets.
- Deletes incomplete multipart uploads based on a user-defined rule.
- Streamlines configuration without the need for IAM roles or attached policies.
- Supports a `--dry-run` mode to preview changes before applying them.
- Allows scoping runs by region or bucket, and configuring the retention period.

## Requirements

- Python 3.10 or later
- AWS account credentials with necessary permissions
- Boto3 library

## Usage

1. Ensure you have Python 3.10+ installed.
2. Install the required libraries by running `pip install -r requirements.txt` in your terminal.
3. Configure your AWS credentials using `aws configure`.
4. Preview the changes with `python s3_lifecycle_rule_configurator.py --dry-run`.
5. Apply the rules by running `python s3_lifecycle_rule_configurator.py`.
6. Review the output log for details on applied lifecycle rules.

### Options

| Option | Description |
|---|---|
| `--days DAYS` | Days after initiation to abort incomplete multipart uploads (default: 7). |
| `--dry-run` | Report the changes that would be made without modifying any bucket. |
| `--region REGION` | Only process buckets in this region. Repeatable. Default: all regions. |
| `--bucket BUCKET` | Only process this bucket name. Repeatable. Default: all buckets. |
| `--profile PROFILE` | AWS credentials profile to use. |
| `--verbose` | Enable debug logging. |

## Example

```bash
# Preview across the whole account (no changes made)
python s3_lifecycle_rule_configurator.py --dry-run

# Apply a 10-day rule to two specific regions
python s3_lifecycle_rule_configurator.py --days 10 --region us-east-1 --region eu-west-1
```

## Script Output

Upon running the script, you'll see output similar to the following:

```bash
python3 s3_lifecycle_rule_configurator.py

INFO: Bucket 'bucket-1' already has a policy to delete incomplete multipart uploads.
INFO: Bucket 'bucket-2' already has a policy to delete incomplete multipart uploads.
INFO: Bucket 'bucket-3' already has a policy to delete incomplete multipart uploads.
INFO: Appended new lifecycle rule to bucket 'new-bucket-1'.
INFO: Appended new lifecycle rule to bucket 'new-bucket-2'.
INFO: Processed 5 bucket(s) with 0 failure(s).
INFO: Script completed successfully.
```
