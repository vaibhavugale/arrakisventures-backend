import asyncio
from datetime import timedelta
from decimal import Decimal
import hashlib
import logging

from sqlmodel import select

from app.core.config import settings
from app.core.database import async_session_factory, dispose_engine
from app.core.security import hash_password
from app.enums.marketplace import (
    AuctionStatus,
    EmbeddingStatus,
    IngestionOperation,
    IngestionStatus,
    ListingType,
    ProductStatus,
    UserRole,
)
from app.models.base import utc_now
from app.models.category import Category
from app.models.ingestion_job import IngestionJob
from app.models.product import Product
from app.models.product_embedding import ProductEmbedding
from app.models.user import User
from app.repositories.category_repository import CategoryRepository
from app.repositories.user_repository import UserRepository
from app.services.ai_provider import get_ai_provider
from app.services.embedding_service import build_product_embedding_text

logger = logging.getLogger(__name__)

CATEGORIES_SEED = [
    ("Electronics", "electronics", "Smartphones, laptops, audio, and cameras"),
    ("Home & Furniture", "home-furniture", "Sofas, desks, lighting, and decor"),
    ("Fashion & Watches", "fashion-watches", "Luxury watches, jackets, and sneakers"),
    ("Collectibles & Art", "collectibles-art", "Vintage items, vinyl, and memorabilia"),
    ("Sports & Outdoors", "sports-outdoors", "Bicycles, fitness gear, and camping"),
]

# 32 products across 5 categories & 3 listing types (prices in INR)
PRODUCTS_SEED: list[dict[str, object]] = [
    # Electronics (8)
    {
        "title": "Samsung Galaxy S25 Ultra 512GB",
        "category": "electronics",
        "description": "Flagship Android smartphone with titanium frame and 200MP camera.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("119999.00"),
        "stock": 8,
        "specs": {"brand": "Samsung", "storage": "512GB", "tags": ["smartphone", "5g", "flagship"]},
    },
    {
        "title": "Apple MacBook Air M3 13-inch",
        "category": "electronics",
        "description": "Lightweight laptop with 16GB unified memory and 512GB SSD.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("114900.00"),
        "stock": 5,
        "specs": {"brand": "Apple", "ram": "16GB", "tags": ["laptop", "ultrabook", "m3"]},
    },
    {
        "title": "Sony WH-1000XM5 Wireless Headphones",
        "category": "electronics",
        "description": "Industry-leading active noise cancelling over-ear Bluetooth headphones.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("24990.00"),
        "stock": 12,
        "specs": {"brand": "Sony", "battery": "30h", "tags": ["audio", "anc", "wireless"]},
    },
    {
        "title": "Keychron Q1 Pro Mechanical Keyboard",
        "category": "electronics",
        "description": "Wireless custom aluminum mechanical keyboard with tactile switches.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("16500.00"),
        "stock": 10,
        "specs": {"brand": "Keychron", "layout": "75%", "tags": ["keyboard", "mechanical"]},
    },
    {
        "title": "Fujifilm X100V Compact Camera",
        "category": "electronics",
        "description": "Classic rangefinder-style APS-C digital camera with 23mm f/2 lens.",
        "listing_type": ListingType.AUCTION,
        "starting_price": Decimal("75000.00"),
        "min_bid_increment": Decimal("2000.00"),
        "stock": 1,
        "specs": {"brand": "Fujifilm", "sensor": "APS-C", "tags": ["camera", "photography"]},
    },
    {
        "title": "iPad Pro 11-inch M4 Wi-Fi",
        "category": "electronics",
        "description": "Ultra-thin OLED tablet ideal for digital illustration and productivity.",
        "listing_type": ListingType.AUCTION_WITH_BUY_NOW,
        "starting_price": Decimal("65000.00"),
        "buy_now_price": Decimal("92000.00"),
        "min_bid_increment": Decimal("1500.00"),
        "stock": 1,
        "specs": {"brand": "Apple", "display": "OLED", "tags": ["tablet", "ipad"]},
    },
    {
        "title": "LG 27-inch 4K IPS Monitor",
        "category": "electronics",
        "description": "USB-C 4K UHD monitor for coding, photo editing, and dual-screen setups.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("32999.00"),
        "stock": 7,
        "specs": {"brand": "LG", "resolution": "4K", "tags": ["monitor", "4k", "desk"]},
    },
    {
        "title": "Nintendo Switch OLED Console",
        "category": "electronics",
        "description": "Portable hybrid gaming console with vibrant 7-inch OLED screen.",
        "listing_type": ListingType.AUCTION_WITH_BUY_NOW,
        "starting_price": Decimal("18000.00"),
        "buy_now_price": Decimal("29500.00"),
        "min_bid_increment": Decimal("500.00"),
        "stock": 1,
        "specs": {"brand": "Nintendo", "edition": "OLED", "tags": ["gaming", "console"]},
    },
    # Home & Furniture (7)
    {
        "title": "Red Leather 3-Seater Sofa",
        "category": "home-furniture",
        "description": "Full-grain crimson red leather sofa with solid teak wood legs.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("44999.00"),
        "stock": 3,
        "specs": {"color": "Red", "material": "Leather", "tags": ["sofa", "living room", "leather"]},
    },
    {
        "title": "Ergonomic Mesh Office Chair",
        "category": "home-furniture",
        "description": "Adjustable lumbar support, 4D armrests, and breathable mesh backrest.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("18500.00"),
        "stock": 15,
        "specs": {"color": "Charcoal", "material": "Mesh", "tags": ["chair", "office", "ergonomic"]},
    },
    {
        "title": "Solid Sheesham Wood Dining Table",
        "category": "home-furniture",
        "description": "Handcrafted 6-seater dining table in warm walnut finish.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("38000.00"),
        "stock": 2,
        "specs": {"material": "Sheesham Wood", "seats": 6, "tags": ["dining", "wood", "table"]},
    },
    {
        "title": "Mid-Century Velvet Accent Chair",
        "category": "home-furniture",
        "description": "Emerald green velvet armchair with brass-tipped legs.",
        "listing_type": ListingType.AUCTION,
        "starting_price": Decimal("8500.00"),
        "min_bid_increment": Decimal("500.00"),
        "stock": 1,
        "specs": {"color": "Emerald Green", "material": "Velvet", "tags": ["chair", "accent"]},
    },
    {
        "title": "Motorized Standing Desk 140cm",
        "category": "home-furniture",
        "description": "Dual-motor height-adjustable sit-stand desk with memory presets.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("27999.00"),
        "stock": 6,
        "specs": {"width_cm": 140, "color": "Oak/Black", "tags": ["desk", "wfh", "standing"]},
    },
    {
        "title": "Chesterfield Tan Leather Sofa",
        "category": "home-furniture",
        "description": "Tufted cognac tan genuine leather 3-seater sofa.",
        "listing_type": ListingType.AUCTION_WITH_BUY_NOW,
        "starting_price": Decimal("42000.00"),
        "buy_now_price": Decimal("68000.00"),
        "min_bid_increment": Decimal("1500.00"),
        "stock": 1,
        "specs": {"color": "Tan", "material": "Leather", "tags": ["sofa", "chesterfield"]},
    },
    {
        "title": "Minimalist Arc Floor Lamp",
        "category": "home-furniture",
        "description": "Matte black metal arc lamp with warm dimmable LED bulb.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("6499.00"),
        "stock": 9,
        "specs": {"color": "Matte Black", "tags": ["lamp", "lighting", "minimalist"]},
    },
    # Fashion & Watches (6)
    {
        "title": "Seiko Prospex Automatic Diver Watch",
        "category": "fashion-watches",
        "description": "200m water-resistant stainless steel automatic diver wristwatch.",
        "listing_type": ListingType.AUCTION_WITH_BUY_NOW,
        "starting_price": Decimal("28000.00"),
        "buy_now_price": Decimal("45000.00"),
        "min_bid_increment": Decimal("1000.00"),
        "stock": 1,
        "specs": {"brand": "Seiko", "movement": "Automatic", "tags": ["watch", "diver"]},
    },
    {
        "title": "Full-Grain Black Leather Biker Jacket",
        "category": "fashion-watches",
        "description": "Classic asymmetrical moto jacket crafted from supple lambskin leather.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("14999.00"),
        "stock": 4,
        "specs": {"color": "Black", "material": "Leather", "size": "L", "tags": ["jacket", "leather"]},
    },
    {
        "title": "Tissot PRX Powermatic 80 Watch",
        "category": "fashion-watches",
        "description": "Integrated-bracelet Swiss automatic watch with waffle blue dial.",
        "listing_type": ListingType.AUCTION,
        "starting_price": Decimal("35000.00"),
        "min_bid_increment": Decimal("1000.00"),
        "stock": 1,
        "specs": {"brand": "Tissot", "dial": "Blue", "tags": ["watch", "swiss"]},
    },
    {
        "title": "Handcrafted Chelsea Suede Boots",
        "category": "fashion-watches",
        "description": "Goodyear-welted espresso brown suede Chelsea boots.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("8999.00"),
        "stock": 6,
        "specs": {"color": "Brown", "material": "Suede", "size": "UK 9", "tags": ["boots", "shoes"]},
    },
    {
        "title": "Casio G-Shock CasiOak Metal Watch",
        "category": "fashion-watches",
        "description": "Octagonal stainless bezel shock-resistant sports watch.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("12995.00"),
        "stock": 11,
        "specs": {"brand": "Casio", "tags": ["watch", "sports"]},
    },
    {
        "title": "Vintage Omega Seamaster 1972",
        "category": "fashion-watches",
        "description": "Serviced vintage Swiss dress watch with silver sunburst dial.",
        "listing_type": ListingType.AUCTION,
        "starting_price": Decimal("55000.00"),
        "min_bid_increment": Decimal("2500.00"),
        "stock": 1,
        "specs": {"brand": "Omega", "year": 1972, "tags": ["vintage", "watch"]},
    },
    # Collectibles & Art (6)
    {
        "title": "1965 Vintage Brass Ship Telegraph",
        "category": "collectibles-art",
        "description": "Authentic nautical engine order telegraph restored to display condition.",
        "listing_type": ListingType.AUCTION,
        "starting_price": Decimal("22000.00"),
        "min_bid_increment": Decimal("1000.00"),
        "stock": 1,
        "specs": {"material": "Brass", "era": "1960s", "tags": ["antique", "nautical"]},
    },
    {
        "title": "Pink Floyd Dark Side Vinyl LP First Press",
        "category": "collectibles-art",
        "description": "Collector-grade vinyl LP with original gatefold sleeve and posters.",
        "listing_type": ListingType.AUCTION_WITH_BUY_NOW,
        "starting_price": Decimal("6000.00"),
        "buy_now_price": Decimal("14000.00"),
        "min_bid_increment": Decimal("500.00"),
        "stock": 1,
        "specs": {"format": "Vinyl LP", "condition": "VG+", "tags": ["vinyl", "music"]},
    },
    {
        "title": "Framed Abstract Oil Canvas 36x24",
        "category": "collectibles-art",
        "description": "Original textured palette-knife oil painting in floating oak frame.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("19500.00"),
        "stock": 1,
        "specs": {"medium": "Oil on Canvas", "size": "36x24 in", "tags": ["art", "painting"]},
    },
    {
        "title": "Polaroid SX-70 Folding Instant Camera",
        "category": "collectibles-art",
        "description": "Iconic 1970s chrome-and-leather SLR instant film camera, tested working.",
        "listing_type": ListingType.AUCTION_WITH_BUY_NOW,
        "starting_price": Decimal("15000.00"),
        "buy_now_price": Decimal("26000.00"),
        "min_bid_increment": Decimal("500.00"),
        "stock": 1,
        "specs": {"brand": "Polaroid", "era": "1970s", "tags": ["camera", "retro"]},
    },
    {
        "title": "Signed Cricket World Cup Miniature Bat",
        "category": "collectibles-art",
        "description": "Display-cased commemorative wooden cricket bat with certificate.",
        "listing_type": ListingType.AUCTION,
        "starting_price": Decimal("12000.00"),
        "min_bid_increment": Decimal("500.00"),
        "stock": 1,
        "specs": {"sport": "Cricket", "tags": ["memorabilia", "signed"]},
    },
    {
        "title": "Japanese Ceramic Matcha Tea Set",
        "category": "collectibles-art",
        "description": "Hand-glazed Mino ware matcha bowl, bamboo whisk, and scoop.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("4200.00"),
        "stock": 8,
        "specs": {"origin": "Japan", "material": "Ceramic", "tags": ["tea", "ceramic"]},
    },
    # Sports & Outdoors (5)
    {
        "title": "Trek Marlin 7 Mountain Bike",
        "category": "sports-outdoors",
        "description": "29-inch aluminum hardtail MTB with RockShox fork and hydraulic disc brakes.",
        "listing_type": ListingType.AUCTION_WITH_BUY_NOW,
        "starting_price": Decimal("32000.00"),
        "buy_now_price": Decimal("48000.00"),
        "min_bid_increment": Decimal("1000.00"),
        "stock": 1,
        "specs": {"brand": "Trek", "wheel_size": "29in", "tags": ["bicycle", "mtb"]},
    },
    {
        "title": "Adjustable Cast Iron Dumbbell Set 24kg",
        "category": "sports-outdoors",
        "description": "Space-saving dial-adjustable dumbbell pair from 2.5kg to 24kg.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("11999.00"),
        "stock": 10,
        "specs": {"weight": "24kg", "tags": ["fitness", "gym", "weights"]},
    },
    {
        "title": "Ultralight 2-Person Backpacking Tent",
        "category": "sports-outdoors",
        "description": "Waterproof 3-season ripstop nylon camping tent weighing 1.8kg.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("9499.00"),
        "stock": 6,
        "specs": {"capacity": 2, "weight_kg": 1.8, "tags": ["camping", "tent"]},
    },
    {
        "title": "Yonex Astrox 99 Pro Badminton Racket",
        "category": "sports-outdoors",
        "description": "Head-heavy tournament badminton racket strung at 26 lbs.",
        "listing_type": ListingType.FIXED_PRICE,
        "price": Decimal("13800.00"),
        "stock": 7,
        "specs": {"brand": "Yonex", "weight": "4U", "tags": ["badminton", "racket"]},
    },
    {
        "title": "Garmin Forerunner 265 GPS Running Watch",
        "category": "sports-outdoors",
        "description": "AMOLED multisport GPS smartwatch with training readiness metrics.",
        "listing_type": ListingType.AUCTION_WITH_BUY_NOW,
        "starting_price": Decimal("24000.00"),
        "buy_now_price": Decimal("38500.00"),
        "min_bid_increment": Decimal("1000.00"),
        "stock": 1,
        "specs": {"brand": "Garmin", "gps": True, "tags": ["running", "smartwatch"]},
    },
]


async def seed_marketplace() -> None:
    """Seed users, categories, 32 products, and best-effort embeddings."""
    user_repo = UserRepository()
    cat_repo = CategoryRepository()
    ai_provider = get_ai_provider()

    try:
        async with async_session_factory() as session:
            admin = await user_repo.get_by_email(session, "vaibhav1262002@gmail.com")
            if admin is None:
                admin = await user_repo.create_user(
                    session,
                    User(
                        name="Vaibhav",
                        email="vaibhav1262002@gmail.com",
                        password_hash=hash_password("Vaibhav@123"),
                        role=UserRole.SUPER_ADMIN,
                        is_active=True,
                    ),
                )

            for buyer_name, buyer_email in (
                ("Rahul Sharma", "buyer1@example.com"),
                ("Ananya Verma", "buyer2@example.com"),
            ):
                if await user_repo.get_by_email(session, buyer_email) is None:
                    await user_repo.create_user(
                        session,
                        User(
                            name=buyer_name,
                            email=buyer_email,
                            password_hash=hash_password("Buyer@123"),
                            role=UserRole.BUYER,
                            is_active=True,
                        ),
                    )

            categories_by_slug: dict[str, Category] = {}
            for name, slug, desc in CATEGORIES_SEED:
                existing_cat = await cat_repo.get_by_name_or_slug(
                    session, name=name, slug=slug
                )
                if existing_cat is None:
                    existing_cat = await cat_repo.create(
                        session,
                        Category(name=name, slug=slug, description=desc),
                    )
                categories_by_slug[slug] = existing_cat

            created_count = 0
            embedded_count = 0
            for item in PRODUCTS_SEED:
                title = str(item["title"])
                existing_prod = (
                    await session.exec(select(Product).where(Product.title == title))
                ).first()

                category = categories_by_slug[str(item["category"])]
                if existing_prod is None:
                    now = utc_now()
                    is_auction = item["listing_type"] != ListingType.FIXED_PRICE
                    product = Product(
                        seller_id=admin.id,
                        category_id=category.id,
                        title=title,
                        description=str(item["description"]),
                        listing_type=item["listing_type"],  # type: ignore[arg-type]
                        price=item.get("price"),  # type: ignore[arg-type]
                        starting_price=item.get("starting_price"),  # type: ignore[arg-type]
                        buy_now_price=item.get("buy_now_price"),  # type: ignore[arg-type]
                        min_bid_increment=item.get("min_bid_increment"),  # type: ignore[arg-type]
                        auction_start_time=now if is_auction else None,
                        auction_end_time=(now + timedelta(days=7)) if is_auction else None,
                        auction_status=AuctionStatus.ACTIVE if is_auction else None,
                        stock=1 if is_auction else int(item["stock"]),  # type: ignore[call-overload]
                        specifications=dict(item.get("specs") or {}),  # type: ignore[call-overload]
                        status=ProductStatus.ACTIVE,
                        embedding_status=EmbeddingStatus.PENDING,
                    )
                    session.add(product)
                    await session.flush()
                    job = IngestionJob(
                        product_id=product.id,
                        operation=IngestionOperation.CREATE,
                        status=IngestionStatus.PENDING,
                    )
                    session.add(job)
                    created_count += 1
                else:
                    product = existing_prod
                    job = None

                if product.embedding is None:
                    text = build_product_embedding_text(
                        product, category_name=category.name
                    )
                    vector = await ai_provider.generate_embedding(text)
                    if vector is not None:
                        now_emb = utc_now()
                        model_name = (
                            settings.GEMINI_EMBEDDING_MODEL
                            if settings.AI_PROVIDER == "gemini"
                            else settings.OLLAMA_EMBEDDING_MODEL
                        )
                        content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
                        session.add(
                            ProductEmbedding(
                                product_id=product.id,
                                chunk_index=0,
                                chunk_text=text,
                                embedding=vector,
                                content_hash=content_hash,
                                embedding_model=model_name,
                                embedding_version=product.embedding_version,
                            )
                        )
                        product.embedding = vector
                        product.embedding_status = EmbeddingStatus.COMPLETED
                        product.embedding_updated_at = now_emb
                        session.add(product)
                        if job is not None:
                            job.status = IngestionStatus.COMPLETED
                            job.processed_at = now_emb
                            session.add(job)
                        embedded_count += 1

            await session.commit()
            print(
                f"Seed complete: categories={len(categories_by_slug)}, "
                f"new_products={created_count}, embeddings_generated={embedded_count}"
            )
    finally:
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(seed_marketplace())

