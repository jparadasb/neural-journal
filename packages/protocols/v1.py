from collections.abc import Iterator
from datetime import timedelta
from typing import Annotated, Literal, Protocol
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Count = Annotated[int, Field(strict=True, ge=0, lt=2**63)]
Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.-]{1,64}$")]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Notification(Record):
    characteristic: UUID
    sequence: Count
    monotonic_us: Count
    payload_hex: str = Field(pattern=r"^(?:[a-f0-9A-F]{2}){1,512}$")
    native_counter: Annotated[int, Field(strict=True, ge=0, le=65535)] | None = None


class Batch(Record):
    schema_version: Literal[1]
    gateway_id: Name
    device_id: Name
    source: Literal["synthetic", "muse_ble"]
    session_id: UUID
    segment_id: UUID
    segment_index: Annotated[int, Field(strict=True, ge=0, lt=2**31)]
    batch_id: UUID
    batch_index: Count
    monotonic_us: Count
    utc: AwareDatetime
    dropped: Count
    battery_percent: float | None = Field(None, ge=0, le=100, strict=True)
    final: bool = Field(False, strict=True)
    notifications: list[Notification] = Field(max_length=512)

    def timestamp(self, n: Notification):
        return self.utc + timedelta(microseconds=n.monotonic_us - self.monotonic_us)

    @model_validator(mode="after")
    def check_time(self):
        if not self.notifications and not (
            self.final and self.batch_index > 0 and self.source == "muse_ble"
        ):
            raise ValueError("empty batch")
        for n in self.notifications:
            if (
                n.monotonic_us > self.monotonic_us
                or self.monotonic_us - n.monotonic_us > 60_000_000
            ):
                raise ValueError("invalid clock anchor")
            try:
                self.timestamp(n)
            except OverflowError:
                raise ValueError("invalid time")
        return self


class Source(Protocol):
    def batches(self) -> Iterator[Batch]: ...
