"""An in-memory S3 client double for offline storage tests: the same calls, keys and checksums, no network."""

from __future__ import annotations

import base64
import hashlib
import io

from botocore.exceptions import ClientError
from botocore.response import StreamingBody


def client_error(code: str, status: int) -> ClientError:
    return ClientError(
        {"Error": {"Code": code, "Message": code}, "ResponseMetadata": {"HTTPStatusCode": status}}, "FakeS3"
    )


class FakeS3Client:
    """Dict-backed objects keyed exactly like the bucket; PutObject verifies ContentMD5 like S3 does."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.puts: list[str] = []

    def head_object(self, *, Bucket: str, Key: str) -> dict:
        if Key not in self.objects:
            raise client_error("404", 404)
        data, mime = self.objects[Key]
        return {"ContentLength": len(data), "ContentType": mime}

    def get_object(self, *, Bucket: str, Key: str, Range: str | None = None) -> dict:
        if Key not in self.objects:
            raise client_error("NoSuchKey", 404)
        data, _mime = self.objects[Key]
        if Range is not None:
            start, end = (int(part) for part in Range.removeprefix("bytes=").split("-"))
            data = data[start : end + 1]
        return {"Body": StreamingBody(io.BytesIO(data), len(data)), "ContentLength": len(data)}

    def put_object(
        self, *, Bucket: str, Key: str, Body: bytes, ContentType: str, ContentMD5: str | None = None
    ) -> dict:
        data = Body if isinstance(Body, bytes) else Body.read()
        if ContentMD5 is not None:
            expected = base64.b64encode(hashlib.md5(data, usedforsecurity=False).digest()).decode()
            if ContentMD5 != expected:
                raise client_error("BadDigest", 400)
        self.objects[Key] = (data, ContentType)
        self.puts.append(Key)
        return {"ETag": f'"{hashlib.md5(data, usedforsecurity=False).hexdigest()}"'}

    def delete_object(self, *, Bucket: str, Key: str) -> dict:
        self.objects.pop(Key, None)
        return {}

    def delete_objects(self, *, Bucket: str, Delete: dict) -> dict:
        for item in Delete.get("Objects", []):
            self.objects.pop(item["Key"], None)
        return {"Deleted": Delete.get("Objects", [])}

    def get_paginator(self, operation: str) -> FakePaginator:
        assert operation == "list_objects_v2"
        return FakePaginator(self)


class FakePaginator:
    """Pages two keys at a time so listing code must follow continuation."""

    def __init__(self, client: FakeS3Client) -> None:
        self.client = client

    def paginate(self, *, Bucket: str, Prefix: str, **_kw):
        keys = sorted(key for key in self.client.objects if key.startswith(Prefix))
        for start in range(0, len(keys), 2):
            page = keys[start : start + 2]
            truncated = start + 2 < len(keys)
            yield {
                "Contents": [{"Key": key} for key in page],
                "IsTruncated": truncated,
                **({"NextContinuationToken": str(start + 2)} if truncated else {}),
            }
