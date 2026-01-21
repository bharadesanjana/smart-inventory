from datetime import datetime, date
from typing import List

from fastapi import FastAPI, Request, UploadFile, File, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from sqlalchemy import (
    create_engine,
    Column,
    Integer,
    String,
    Float,
    Date,
    DateTime,
    ForeignKey,
    func,
)
from sqlalchemy.orm import sessionmaker, declarative_base, relationship, Session

import pandas as pd
import os


# ---------------- DB SETUP ----------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_URL = f"sqlite:///{os.path.join(BASE_DIR, 'inventory.db')}"

engine = create_engine(DB_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()


class Product(Base):
    __tablename__ = "products"

    id = Column(Integer, primary_key=True)
    sku = Column(String, unique=True, index=True)
    name = Column(String)
    category = Column(String, nullable=True)
    cost_price = Column(Float, default=0.0)
    selling_price = Column(Float, default=0.0)
    current_stock = Column(Integer, default=0)
    lead_time_days = Column(Integer, default=3)
    created_at = Column(DateTime, default=datetime.utcnow)

    sales = relationship("Sale", back_populates="product")


class Sale(Base):
    __tablename__ = "sales"

    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey("products.id"))
    sale_date = Column(Date)
    quantity = Column(Integer)
    selling_price_at_time = Column(Float)

    product = relationship("Product", back_populates="sales")


def init_db():
    Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------- APP SETUP ----------------

app = FastAPI(title="Smart Inventory Analyzer")

if not os.path.exists("templates"):
    os.makedirs("templates")

if not os.path.exists("static"):
    os.makedirs("static")

app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")


# ---------------- LOGIC ----------------

def compute_reorder(db: Session):
    data = []
    products: List[Product] = db.query(Product).all()

    for p in products:
        if len(p.sales) == 0:
            continue

        total_qty = sum(s.quantity for s in p.sales)
        dates = [s.sale_date for s in p.sales]
        days = max((max(dates) - min(dates)).days, 1)

        avg_daily = total_qty / days
        reorder_point = avg_daily * p.lead_time_days

        if p.current_stock < reorder_point:
            data.append({
                "product": p,
                "avg": round(avg_daily, 2),
                "reorder_point": int(reorder_point),
                "suggest_qty": int(reorder_point - p.current_stock) + 1
            })

    return data


# ---------------- ROUTES ----------------

@app.get("/", response_class=HTMLResponse)
def home(request: Request, db: Session = Depends(get_db)):
    products = db.query(Product).all()

    return templates.TemplateResponse(
        "index.html",
        {"request": request, "products": products},
    )


@app.post("/add-product")
def add_product(
    sku: str = Form(...),
    name: str = Form(...),
    current_stock: int = Form(0),
    db: Session = Depends(get_db),
):
    prod = Product(
        sku=sku,
        name=name,
        current_stock=current_stock
    )

    db.add(prod)
    db.commit()

    return RedirectResponse(url="/", status_code=302)


@app.post("/upload-sales")
async def upload_sales(csv: UploadFile = File(...), db: Session = Depends(get_db)):

    df = pd.read_csv(csv.file)

    for _, row in df.iterrows():
        sku = row["sku"]
        product = db.query(Product).filter(Product.sku == sku).first()
        if not product:
            continue

        sale = Sale(
            product_id=product.id,
            sale_date=pd.to_datetime(row["date"]).date(),
            quantity=int(row["qty"]),
            selling_price_at_time=float(row["price"]),
        )
        db.add(sale)
        product.current_stock -= int(row["qty"])

    db.commit()

    return RedirectResponse(url="/", status_code=302)


@app.get("/reorder", response_class=HTMLResponse)
def reorder_page(request: Request, db: Session = Depends(get_db)):
    data = compute_reorder(db)

    return templates.TemplateResponse(
        "reorder.html",
        {"request": request, "data": data},
    )


@app.on_event("startup")
def startup():
    init_db()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
