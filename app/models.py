"""Models Pydantic: blocs de ticket i peticions de l'API."""
from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field

Align = Literal["left", "center", "right"]
BarcodeKind = Literal[
    "CODE128", "CODE39", "EAN13", "EAN8", "UPC-A", "UPC-E", "ITF", "NW7", "CODE93"
]


class TextBlock(BaseModel):
    type: Literal["text"] = "text"
    text: str = Field("", max_length=10000)
    align: Align = "left"
    font: Literal["a", "b"] = "a"
    bold: bool = False
    underline: int = Field(0, ge=0, le=2)
    width: int = Field(1, ge=1, le=8)
    height: int = Field(1, ge=1, le=8)
    invert: bool = False
    wrap: bool = True


class ColumnsBlock(BaseModel):
    """Una línia amb text a l'esquerra i a la dreta (p.ex. preu)."""

    type: Literal["columns"] = "columns"
    left: str = Field("", max_length=200)
    right: str = Field("", max_length=200)
    fill: str = Field(" ", min_length=1, max_length=1)
    font: Literal["a", "b"] = "a"
    bold: bool = False
    width: int = Field(1, ge=1, le=8)
    height: int = Field(1, ge=1, le=8)


class LineBlock(BaseModel):
    type: Literal["line"] = "line"
    char: str = Field("-", min_length=1, max_length=1)
    font: Literal["a", "b"] = "a"


class QRBlock(BaseModel):
    type: Literal["qr"] = "qr"
    data: str = Field(..., min_length=1, max_length=2000)
    size: int = Field(6, ge=1, le=16)
    ec: Literal["L", "M", "Q", "H"] = "M"
    align: Align = "center"
    native: bool = False


class BarcodeBlock(BaseModel):
    type: Literal["barcode"] = "barcode"
    data: str = Field(..., min_length=1, max_length=200)
    kind: BarcodeKind = "CODE128"
    height: int = Field(80, ge=1, le=255)
    width: int = Field(3, ge=2, le=6)
    text_pos: Literal["BELOW", "ABOVE", "BOTH", "OFF"] = "BELOW"
    align: Align = "center"


class ImageBlock(BaseModel):
    type: Literal["image"] = "image"
    data: str = Field(..., min_length=8, max_length=16_000_000)  # base64 o data URL
    width_pct: int = Field(100, ge=5, le=100)
    dither: Literal["floyd", "threshold"] = "floyd"
    threshold: int = Field(128, ge=1, le=254)
    align: Align = "center"
    invert: bool = False


class FeedBlock(BaseModel):
    type: Literal["feed"] = "feed"
    lines: int = Field(1, ge=1, le=50)


class CutBlock(BaseModel):
    type: Literal["cut"] = "cut"
    mode: Literal["full", "partial"] = "partial"
    feed: int | None = Field(None, ge=0, le=20)  # línies abans de tallar


class DrawerBlock(BaseModel):
    type: Literal["drawer"] = "drawer"
    pin: Literal[2, 5] = 2


Block = Annotated[
    Union[
        TextBlock,
        ColumnsBlock,
        LineBlock,
        QRBlock,
        BarcodeBlock,
        ImageBlock,
        FeedBlock,
        CutBlock,
        DrawerBlock,
    ],
    Field(discriminator="type"),
]


class ReceiptRequest(BaseModel):
    blocks: list[Block] = Field(..., min_length=1, max_length=300)
    cut: bool = True  # afegeix un tall final si l'últim bloc no ho és
    copies: int = Field(1, ge=1, le=10)
    title: str | None = Field(None, max_length=80)


class TextRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=10000)
    align: Align = "left"
    font: Literal["a", "b"] = "a"
    bold: bool = False
    underline: int = Field(0, ge=0, le=2)
    width: int = Field(1, ge=1, le=8)
    height: int = Field(1, ge=1, le=8)
    invert: bool = False
    cut: bool = True
    copies: int = Field(1, ge=1, le=10)


class ImageRequest(BaseModel):
    data: str = Field(..., min_length=8, max_length=16_000_000)
    width_pct: int = Field(100, ge=5, le=100)
    dither: Literal["floyd", "threshold"] = "floyd"
    threshold: int = Field(128, ge=1, le=254)
    align: Align = "center"
    invert: bool = False
    cut: bool = True


class RawRequest(BaseModel):
    data: str = Field(..., min_length=1, max_length=4_000_000)  # base64


class FeedRequest(BaseModel):
    lines: int = Field(3, ge=1, le=50)


class CutRequest(BaseModel):
    mode: Literal["full", "partial"] = "partial"
    feed: int | None = Field(None, ge=0, le=20)


class DrawerRequest(BaseModel):
    pin: Literal[2, 5] = 2


# ------------------------------------------------------------------- plantilles
class TemplateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    blocks: list[dict] = Field(..., min_length=1, max_length=300)
    sample: dict = Field(default_factory=dict)


class TemplatePrint(BaseModel):
    data: dict = Field(default_factory=dict)
    copies: int = Field(1, ge=1, le=10)
    cut: bool = True


class TemplatePreview(BaseModel):
    data: dict = Field(default_factory=dict)
    blocks: list[dict] | None = None  # permet previsualitzar sense desar


# ---------------------------------------------------------------- contingut ric
class MarkdownRequest(BaseModel):
    markdown: str = Field(..., min_length=1, max_length=100_000)
    cut: bool = True
    copies: int = Field(1, ge=1, le=10)


class HtmlRequest(BaseModel):
    html: str = Field(..., min_length=1, max_length=500_000)
    dither: Literal["floyd", "threshold"] = "threshold"
    threshold: int = Field(160, ge=1, le=254)
    cut: bool = True
    copies: int = Field(1, ge=1, le=10)


class KeyIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=40)
    perms: list[Literal["read", "print", "admin"]] = Field(default_factory=lambda: ["print"], min_length=1)
