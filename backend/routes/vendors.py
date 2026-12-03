from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db
from models import Vendor
from schemas import VendorIn

router = APIRouter(prefix="/api/vendors", tags=["vendors"])


def ser(v):
    return {c.name: getattr(v, c.name) for c in v.__table__.columns}


@router.get("")
def list_vendors(db: Session = Depends(get_db)):
    return [ser(v) for v in db.query(Vendor).order_by(Vendor.category, Vendor.name)]


@router.post("")
def create(body: VendorIn, db: Session = Depends(get_db)):
    v = Vendor(**body.model_dump()); db.add(v); db.commit()
    return ser(v)


@router.put("/{vid}")
def update(vid: int, body: VendorIn, db: Session = Depends(get_db)):
    v = db.get(Vendor, vid)
    if not v:
        raise HTTPException(404)
    for k, val in body.model_dump().items():
        setattr(v, k, val)
    db.commit()
    return ser(v)


@router.delete("/{vid}")
def delete(vid: int, db: Session = Depends(get_db)):
    v = db.get(Vendor, vid)
    if v:
        db.delete(v); db.commit()
    return {"ok": True}
