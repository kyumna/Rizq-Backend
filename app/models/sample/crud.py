
# # Todo: uncomment this to enable sample crud

# from typing import Any
# from datetime import datetime, timedelta, timezone
# import uuid

# from sqlmodel.ext.asyncio.session import AsyncSession
# from sqlmodel import Session, select, or_
# from sqlalchemy import update

# from app.models.sample.model import  Sample, SampleBase


# async def create_sample(db: AsyncSession, sample: SampleBase) -> SampleBase:
#     sample = Sample(**sample.model_dump())
#     db.add(sample)
#     await db.commit()
#     await db.refresh(sample)
#     return sample


