"""Create the local object-storage bucket. Development only."""

import time
from typing import Any

import boto3
from botocore.exceptions import ClientError, EndpointConnectionError
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create the configured storage bucket if missing (development only)."

    def handle(self, *args: Any, **options: Any) -> None:
        if settings.IS_PRODUCTION:
            raise CommandError("ensure_dev_bucket is for local development only")
        client = boto3.client(
            "s3",
            endpoint_url=settings.STORAGE_ENDPOINT_URL,
            region_name=settings.STORAGE_REGION,
            aws_access_key_id=settings.STORAGE_ACCESS_KEY_ID,
            aws_secret_access_key=settings.STORAGE_SECRET_ACCESS_KEY,
        )
        # The storage container can take a few seconds to accept connections.
        for attempt in range(30):
            try:
                client.head_bucket(Bucket=settings.STORAGE_BUCKET)
                self.stdout.write(f"Bucket {settings.STORAGE_BUCKET!r} exists.")
                return
            except EndpointConnectionError:
                if attempt == 29:
                    raise
                time.sleep(2)
            except ClientError:
                client.create_bucket(Bucket=settings.STORAGE_BUCKET)
                self.stdout.write(
                    self.style.SUCCESS(f"Created bucket {settings.STORAGE_BUCKET!r}.")
                )
                return
