from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from database import get_db
from models import FlatTenant
from schemas import FlatPatch

router = APIRouter(prefix="/api/flats", tags=["flats"])


def ser(f):
    return {c.name: getattr(f, c.name) for c in f.__table__.columns}


@router.get("")
def list_flats(db: Session = Depends(get_db)):
    return [ser(f) for f in db.query(FlatTenant).order_by(FlatTenant.flat_number)]


@router.patch("/{flat_id}")
def patch_flat(flat_id: int, body: FlatPatch, db: Session = Depends(get_db)):
    f = db.get(FlatTenant, flat_id)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(f, k, v)
    db.commit()
    return ser(f)
