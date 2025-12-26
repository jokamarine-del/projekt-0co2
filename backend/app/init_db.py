from .db import engine, Base
from .models import Upload

def init_db():
    Base.metadata.create_all(bind=engine)