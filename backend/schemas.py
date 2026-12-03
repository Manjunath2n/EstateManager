from pydantic import BaseModel


class VendorIn(BaseModel):
    name: str
    category: str
    phone: str
    active: bool = True


class FlatPatch(BaseModel):
    tenant_name: str | None = None
    phone: str | None = None
    monthly_rent: int | None = None
    arrears_amount: int | None = None
    rent_status: str | None = None
    preferred_language: str | None = None
    aliases: str | None = None
