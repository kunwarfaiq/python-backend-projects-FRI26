"""The shape every saved book must have (A9, Stage 4).

Raw records from the parser are still website text ("£51.77", "Three",
"In stock (22 available)"). Book turns them into typed values and refuses
anything that does not fit, so books.json only ever holds clean records.
The original text fields are kept next to the parsed values, so any number
can be traced back to exactly what the page said.
"""

import re
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

RATING_WORDS = {"One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5}
PRICE_RE = re.compile(r"^£\s*(\d+(?:\.\d{1,2})?)$")
STOCK_RE = re.compile(r"\((\d+) available\)")


def canonical_url(url: str) -> str:
    """One spelling per book: https, lower-case host, no query string or #fragment.

    Used as the identity key, so the same book found twice is saved once.
    """
    parts = urlsplit(url.strip())
    return urlunsplit(("https", parts.netloc.lower(), parts.path, "", ""))


class Book(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    # identity + provenance
    product_url: HttpUrl
    source_page: HttpUrl
    fetched_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    title: str = Field(min_length=1)
    description: str | None = None  # some books have none; we store null, never a made-up value

    # what the page said ...
    price_text: str
    availability_text: str
    rating_text: str
    # ... and what we made of it
    price_gbp: float = Field(gt=0)
    rating: int = Field(ge=1, le=5)
    in_stock: bool
    stock_count: int | None = Field(default=None, ge=0)

    @field_validator("product_url", mode="before")
    @classmethod
    def _canonical(cls, value: str) -> str:
        return canonical_url(value)

    @model_validator(mode="before")
    @classmethod
    def _parse_text_fields(cls, data: dict) -> dict:
        """Fill the typed fields from the raw text. A value we cannot read is an error, not a guess."""
        data = dict(data)

        price_text = data.get("price_text") or ""
        match = PRICE_RE.match(price_text.strip())
        if not match:
            raise ValueError(f"price_text {price_text!r} is not a £ price")
        data["price_gbp"] = float(match.group(1))

        rating_text = data.get("rating_text") or ""
        if rating_text not in RATING_WORDS:
            raise ValueError(f"rating_text {rating_text!r} is not One..Five")
        data["rating"] = RATING_WORDS[rating_text]

        availability = data.get("availability_text") or ""
        if availability.startswith("In stock"):
            data["in_stock"] = True
            count = STOCK_RE.search(availability)
            data["stock_count"] = int(count.group(1)) if count else None
        elif availability.startswith("Out of stock"):
            data["in_stock"] = False
            data["stock_count"] = 0
        else:
            raise ValueError(f"availability_text {availability!r} is not a known stock message")
        return data
