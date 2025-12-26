import io
import boto3
from botocore.client import Config
from .config import MINIO_ENDPOINT, MINIO_ACCESS_KEY, MINIO_SECRET_KEY, MINIO_BUCKET

def get_minio_client():
    return boto3.client(
        "s3",
        endpoint_url=MINIO_ENDPOINT,
        aws_access_key_id=MINIO_ACCESS_KEY,
        aws_secret_access_key=MINIO_SECRET_KEY,
        config=Config(signature_version="s3v4"),
        region_name="us-east-1",
    )

def ensure_bucket():
    client = get_minio_client()
    buckets = [b["Name"] for b in client.list_buckets().get("Buckets", [])]
    if MINIO_BUCKET not in buckets:
        client.create_bucket(Bucket=MINIO_BUCKET)

def upload_bytes(file_bytes: bytes, key: str, content_type: str | None = None):
    client = get_minio_client()
    ensure_bucket()
    client.put_object(
        Bucket=MINIO_BUCKET,
        Key=key,
        Body=io.BytesIO(file_bytes),
        ContentType=content_type or "application/octet-stream",
    )

def download_bytes(key: str) -> tuple[bytes, str | None]:
    client = get_minio_client()
    obj = client.get_object(Bucket=MINIO_BUCKET, Key=key)
    body = obj["Body"].read()
    content_type = obj.get("ContentType")
    return body, content_type

def delete_object(key: str):
    client = get_minio_client()
    client.delete_object(Bucket=MINIO_BUCKET, Key=key)

def get_presigned_url(key: str, expires_in: int = 900) -> str:
    """
    Zwraca presigned URL do obiektu w MINIO_BUCKET ważny expires_in sekund.
    """
    client = get_minio_client()
    return client.generate_presigned_url(
        "get_object",
        Params={"Bucket": MINIO_BUCKET, "Key": key},
        ExpiresIn=expires_in,
    )