# S3 Bucket Lifecycle Rule Configurator

This sample code Python script enables the automation of S3 bucket lifecycle rule configurations, particularly focusing on the automatic deletion of incomplete multipart uploads after a specified period. 

## Overview

The script streamlines the process of managing S3 bucket lifecycle rules without creating IAM roles or attaching policies. It iterates through the existing buckets in the specified AWS account, appends a defined lifecycle rule to each bucket, and ensures the application of specific configurations for managing incomplete multipart uploads.

## Features

- Automates the addition of lifecycle rules to existing S3 buckets.
- Deletes incomplete multipart uploads based on a user-defined rule.
- Streamlines configuration without the need for IAM roles or attached policies.

## Requirements

- Python 3.10 or later
- Boto3 1.36 or later
- AWS credentials with the following permissions:
  - `s3:ListAllMyBuckets`
  - `s3:GetBucketLocation`
  - `s3:GetLifecycleConfiguration`
  - `s3:PutLifecycleConfiguration`

## How it works

- Buckets are grouped by Region and each Region is processed with a regional S3 client, which also covers opt-in Regions.
- A bucket is skipped if it already has an **enabled** `AbortIncompleteMultipartUpload` rule that applies to the **whole bucket**. Disabled rules, or rules scoped to a prefix, tag or object size, don't count.
- The new rule is appended to the existing rules, and the bucket's `TransitionDefaultMinimumObjectSize` setting is preserved.
- A bucket that can't be read or updated (for example, `AccessDenied`) is reported and the script continues with the remaining buckets. The script exits with code 1 if any bucket failed.

> **Warning:** the script modifies the lifecycle configuration of **every** bucket in the account that isn't already covered. Run it with `--dry-run` first and review the output.

## Usage

1. Install the required libraries: `pip install -r requirements.txt`
2. Configure your AWS credentials, for example with `aws configure`.
3. Preview the changes: `python s3_lifecycle_rule_configurator.py --dry-run`
4. Apply the changes: `python s3_lifecycle_rule_configurator.py`

| Option | Description |
|---|---|
| `--dry-run` | Report the changes without applying them. |
| `--days N` | Days after initiation to abort incomplete multipart uploads. Default: 7. The rule ID is `delete-incomplete-mpu-<N>days`. |

## Script Output

Upon running the script, you'll see output similar to the following:

```bash
python3 s3_lifecycle_rule_configurator.py

Bucket 'bucket-1' already has a policy to delete incomplete multipart uploads.
Bucket 'bucket-2' already has a policy to delete incomplete multipart uploads.
...
Appended new lifecycle rule to bucket 'new-bucket-1'
Appended new lifecycle rule to bucket 'new-bucket-2'
Failed to configure bucket 'restricted-bucket': AccessDenied
Script completed: 2 updated, 47 skipped, 1 failed.
```
