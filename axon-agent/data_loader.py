import os
import aiohttp
import boto3
import asyncio
import logging
from botocore.exceptions import BotoCoreError, ClientError

class DataLoader:
    def __init__(self):
        self.s3_endpoint = os.getenv("AXON_S3_ENDPOINT")
        self.s3_access_key = os.getenv("AXON_S3_ACCESS_KEY")
        self.s3_secret_key = os.getenv("AXON_S3_SECRET_KEY")
        self.s3_bucket = os.getenv("AXON_S3_BUCKET", "axon-data")
        self.s3_client = None

        if self.s3_endpoint and self.s3_access_key:
            try:
                self.s3_client = boto3.client(
                    's3',
                    endpoint_url=self.s3_endpoint,
                    aws_access_key_id=self.s3_access_key,
                    aws_secret_access_key=self.s3_secret_key
                )
                print(f"📦 S3 Client initialized for {self.s3_endpoint}/{self.s3_bucket}")
            except Exception as e:
                print(f"⚠️ Failed to init S3 Client: {e}")

    async def fetch(self, payload: dict) -> bytes:
        """
        Fetch data from either 'bucket_path' (S3) or 'url' (HTTP).
        Returns raw bytes or None if failed/not found.
        """
        bucket_path = payload.get("bucket_path")
        url = payload.get("url")

        if bucket_path:
            return await self._fetch_from_s3(bucket_path)
        elif url:
            return await self._fetch_from_url(url)
        
        return None

    async def _fetch_from_s3(self, key: str) -> bytes:
        if not self.s3_client:
            print("Error: S3 requested but client not configured")
            return None

        print(f"⬇️ Downloading S3 object: {key}")
        # boto3 is blocking, so run in executor
        loop = asyncio.get_event_loop()
        try:
            def download():
                response = self.s3_client.get_object(Bucket=self.s3_bucket, Key=key)
                return response['Body'].read()
            
            return await loop.run_in_executor(None, download)
        except (BotoCoreError, ClientError) as e:
            print(f"Error downloading from S3: {e}")
            return None

    async def _fetch_from_url(self, url: str) -> bytes:
        print(f"⬇️ Downloading URL: {url}")
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=30) as resp:
                    if resp.status == 200:
                        return await resp.read()
                    else:
                        print(f"Error fetching URL {url}: Status {resp.status}")
                        return None
        except Exception as e:
            print(f"Error fetching URL: {e}")
            return None
