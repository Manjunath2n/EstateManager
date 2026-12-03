import datetime as dt
from sqlalchemy import Column, Integer, String, Float, Boolean, Text, DateTime, ForeignKey, JSON
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class FlatTenant(Base):
    __tablename__ = "flats_tenants"
    id = Column(Integer, primary_key=True)
    flat_number = Column(String, unique=True, index=True)
    tenant_name = Column(String)
    phone = Column(String, index=True)
    aliases = Column(Text, default="")  # spouse / nicknames / landmarks, comma separated
    preferred_language = Column(String, default="English")  # Hindi | Kannada | English | Hinglish
    monthly_rent = Column(Integer)
    security_deposit = Column(Integer)
    arrears_amount = Column(Integer, default=0)
    rent_status = Column(String, default="PENDING")  # PAID | PENDING | OVERDUE
    lease_end_date = Column(String)


class Vendor(Base):
    __tablename__ = "vendors"
    id = Column(Integer, primary_key=True)
    name = Column(String)
    category = Column(String)  # PLUMBING | ELECTRICAL | CARPENTRY | GENERAL
    phone = Column(String)
    active = Column(Boolean, default=True)


class ActionTicket(Base):
    __tablename__ = "action_tickets"
    id = Column(Integer, primary_key=True)
    flat_id = Column(Integer, ForeignKey("flats_tenants.id"), nullable=True)
    sender_phone = Column(String)
    category = Column(String)  # RENT_PAYMENT | MAINTENANCE | VACATE_NOTICE | OTHER_INFO
    status = Column(String)  # PENDING_OWNER_APPROVAL | APPROVED | HELD_BY_RULE | NEEDS_CLARIFICATION | REJECTED
    confidence_score = Column(Float, default=0.0)
    extracted_json = Column(JSON, default=dict)
    matched_vendor_id = Column(Integer, ForeignKey("vendors.id"), nullable=True)
    vendor_notified = Column(Boolean, default=False)
    draft_reply = Column(Text)
    reply_language = Column(String)
    guardrail_status = Column(String, default="PASS")  # PASS | BLOCKED
    agent_trace_json = Column(JSON, default=dict)
    attachment_url = Column(String, nullable=True)
    created_at = Column(DateTime, default=dt.datetime.utcnow)

    flat = relationship("FlatTenant")
    vendor = relationship("Vendor")


class Message(Base):
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True)
    ticket_id = Column(Integer, ForeignKey("action_tickets.id"), nullable=True)
    phone = Column(String, index=True)  # chat thread key (tenant, unknown sender or vendor phone)
    sender_type = Column(String)  # TENANT | AGENT | OWNER | VENDOR_DISPATCH
    content = Column(Text, default="")
    media_type = Column(String, nullable=True)  # image | pdf | audio
    media_url = Column(String, nullable=True)
    timestamp = Column(DateTime, default=dt.datetime.utcnow)
