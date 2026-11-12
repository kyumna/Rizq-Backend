
# Todo: uncomment this to enable sample model
# import uuid
# from datetime import datetime
# from sqlalchemy import Column, DateTime

# from pydantic import EmailStr
from sqlmodel import Field, SQLModel


# Shared properties
class SampleBase(SQLModel):
    sample_field: str

# # Database model, database table inferred from class name
# class Sample(SampleBase, table=True):
#     id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
