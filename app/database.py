
from sqlalchemy import create_engine, String, Integer, BigInteger, Float, DateTime, Text, JSON, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from app.config import DATABASE_URL

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

class Base(DeclarativeBase):
    pass

class ImageFrame(Base):
    __tablename__ = "image_frames"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    image_id: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    farm_id: Mapped[str] = mapped_column(String(100), index=True)
    field_id: Mapped[str] = mapped_column(String(100), index=True)
    camera_id: Mapped[str] = mapped_column(String(100), index=True)
    captured_at: Mapped[object] = mapped_column(DateTime(timezone=True))
    original_storage_path: Mapped[str] = mapped_column(Text)
    annotated_storage_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    image_width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    image_height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    processing_status: Mapped[str] = mapped_column(String(30), default="pending")
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())

class ImageAnalysis(Base):
    __tablename__ = "image_analysis"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    image_id: Mapped[str] = mapped_column(String(100), index=True)
    vegetation_coverage_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    exposed_soil_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    exg_mean: Mapped[float | None] = mapped_column(Float, nullable=True)
    vari_mean: Mapped[float | None] = mapped_column(Float, nullable=True)
    gli_mean: Mapped[float | None] = mapped_column(Float, nullable=True)
    yellowing_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    weed_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result_json: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())

def init_db():
    Base.metadata.create_all(bind=engine)

