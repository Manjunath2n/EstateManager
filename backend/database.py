import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from models import Base, FlatTenant, Vendor

DB_URL = os.getenv("DATABASE_URL", "sqlite:///./estate.db")
engine = create_engine(DB_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


FLATS = [
    ("A-101", "A.K. Gupta", "+919845000101", "Anil Gupta, Sunita Gupta, Gupta ji, corner flat, A wing", "Hinglish", 22000, 66000, 0, "PENDING", "2027-03-31"),
    ("B-304", "Rajesh Sharma", "+919845000304", "Sharma ji, Rajesh ji, B wing 3rd floor, Neha Sharma", "Hindi", 18000, 54000, 0, "PAID", "2027-01-31"),
    ("C-102", "Priya Nair", "+919845000102", "Priya, Nair madam, C wing ground floor, Arun Nair", "Kannada", 25000, 75000, 24000, "OVERDUE", "2027-06-30"),
    ("D-205", "Meera Iyer", "+919845000205", "Iyer madam, D wing 2nd floor, Venkat Iyer", "English", 30000, 90000, 0, "PAID", "2026-12-31"),
    ("B-201", "Vikram Rao", "+919845000201", "Rao sir, Vikram, B wing 2nd floor", "Hinglish", 20000, 60000, 3000, "PENDING", "2027-02-28"),
]
VENDORS = [
    ("Ramesh Plumber", "PLUMBING", "+91 98450 11122"),
    ("Suresh Electrician", "ELECTRICAL", "+91 98450 22233"),
    ("Mohan Carpenter", "CARPENTRY", "+91 98450 33344"),
]


def init_db():
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if db.query(FlatTenant).count() == 0:
            for f in FLATS:
                db.add(FlatTenant(flat_number=f[0], tenant_name=f[1], phone=f[2], aliases=f[3], preferred_language=f[4],
                                  monthly_rent=f[5], security_deposit=f[6], arrears_amount=f[7], rent_status=f[8], lease_end_date=f[9]))
            for v in VENDORS:
                db.add(Vendor(name=v[0], category=v[1], phone=v[2], active=True))
            db.commit()
