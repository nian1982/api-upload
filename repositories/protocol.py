from typing import Protocol


class IStateRepository(Protocol):
    def save(self, key: str, data: dict, ttl: int | None = None) -> None: ...

    def get(self, key: str) -> dict | None: ...
