"""Private local and S3-compatible object storage."""

from __future__ import annotations

from pathlib import Path
from typing import cast
from uuid import uuid4

from app.config import settings


class Storage:
    def __init__(self) -> None:
        self.backend = settings.storage_backend

    def put(self, project_id: str, filename: str, data: bytes) -> str:
        key = f"{project_id}/{uuid4().hex}/{Path(filename).name}"
        if self.backend == "local":
            path = Path(settings.storage_root).resolve() / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        elif self.backend == "s3":
            import boto3

            client = boto3.client(
                "s3",
                endpoint_url=settings.s3_endpoint_url,
                aws_access_key_id=settings.s3_access_key,
                aws_secret_access_key=settings.s3_secret_key,
            )
            client.put_object(Bucket=settings.s3_bucket, Key=key, Body=data)
        else:
            raise ValueError("STORAGE_BACKEND must be local or s3")
        return key

    def get(self, key: str) -> bytes:
        if self.backend == "local":
            path = (Path(settings.storage_root).resolve() / key).resolve()
            if not path.is_relative_to(Path(settings.storage_root).resolve()):
                raise ValueError("Invalid storage key")
            return path.read_bytes()
        import boto3

        client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
        )
        return cast(bytes, client.get_object(Bucket=settings.s3_bucket, Key=key)["Body"].read())

    def delete(self, key: str) -> None:
        if self.backend == "local":
            path = (Path(settings.storage_root).resolve() / key).resolve()
            if path.is_relative_to(Path(settings.storage_root).resolve()):
                path.unlink(missing_ok=True)
            return
        import boto3

        boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
        ).delete_object(Bucket=settings.s3_bucket, Key=key)

    def check(self) -> bool:
        if self.backend == "local":
            Path(settings.storage_root).mkdir(parents=True, exist_ok=True)
            return True
        import boto3

        client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
        )
        try:
            client.head_bucket(Bucket=settings.s3_bucket)
        except Exception as exc:
            status = getattr(exc, "response", {}).get("ResponseMetadata", {}).get("HTTPStatusCode")
            if status not in (403, 404):
                raise
            try:
                client.create_bucket(Bucket=settings.s3_bucket)
            except Exception:
                client.head_bucket(Bucket=settings.s3_bucket)
        return True


storage = Storage()
