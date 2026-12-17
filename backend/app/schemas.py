from pydantic import BaseModel, Field


class LocalLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)


class AcknowledgeRequest(BaseModel):
    expectedVersion: int = Field(ge=1)


class ReopenRequest(BaseModel):
    expectedVersion: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=2000)
