from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict

from app.core.database import as_utc

# A time sent with its UTC offset. SQLite hands times back without one (they are stored as
# UTC); sent bare, a browser would read them as its own local time and show them hours off.
UtcDateTime = Annotated[datetime, AfterValidator(as_utc)]


class OrmModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page[ItemT](BaseModel):
    items: list[ItemT]
    total: int
    page: int
    page_size: int
