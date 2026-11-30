from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class S3Config:
    endpoint_url: str = "http://localhost:9000"
    access_key: str = "gullak"
    secret_key: str = "gullak123"
    bucket: str = "gullak-raw"
    region: str = "us-east-1"


class MinIORawStore:
    """Immutable S3/MinIO-compatible raw photo store keyed by content hash."""

    def __init__(self, config: S3Config | None = None, client: Any | None = None) -> None:
        self.config = config or S3Config()
        self._client = client

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        import boto3

        self._client = boto3.client(
            "s3",
            endpoint_url=self.config.endpoint_url,
            aws_access_key_id=self.config.access_key,
            aws_secret_access_key=self.config.secret_key,
            region_name=self.config.region,
        )
        return self._client

    def ensure_bucket(self) -> None:
        client = self._get_client()
        existing = {b["Name"] for b in client.list_buckets().get("Buckets", [])}
        if self.config.bucket not in existing:
            client.create_bucket(Bucket=self.config.bucket)

    def put_photo(
        self,
        shop_id: str,
        content: bytes,
        filename: str = "photo.jpg",
        content_type: str = "image/jpeg",
    ) -> tuple[str, str, bool]:
        """Store photo immutably by SHA-256 hash. Returns (image_hash, s3_uri, is_duplicate)."""
        image_hash = hashlib.sha256(content).hexdigest()
        ext = Path(filename).suffix or ".jpg"
        key = f"{shop_id}/{image_hash}{ext}"
        uri = f"s3://{self.config.bucket}/{key}"

        client = self._get_client()
        self.ensure_bucket()
        try:
            client.head_object(Bucket=self.config.bucket, Key=key)
            return image_hash, uri, True
        except Exception:
            client.put_object(
                Bucket=self.config.bucket,
                Key=key,
                Body=content,
                ContentType=content_type,
            )
            return image_hash, uri, False
