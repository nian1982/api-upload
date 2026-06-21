import json

import redis

from upload_api.repositories.protocol import IStateRepository


class RedisStateRepository(IStateRepository):
    def __init__(self, redis_url: str):
        self._client = redis.Redis.from_url(redis_url)

    def save(self, key: str, data: dict, ttl: int | None = None) -> None:
        self._client.set(key, json.dumps(data), ex=ttl or 3600)

    def get(self, key: str) -> dict | None:
        val = self._client.get(key)
        return json.loads(val) if val else None
