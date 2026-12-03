from models import Message


def add_message(db, phone, sender_type, content="", ticket_id=None, media_type=None, media_url=None):
    m = Message(phone=phone, sender_type=sender_type, content=content, ticket_id=ticket_id, media_type=media_type, media_url=media_url)
    db.add(m)
    db.flush()
    return m
