from enum import Enum


class UserRole(str, Enum):
    """Supported user roles in the marketplace."""

    BUYER = "BUYER"
    SELLER = "SELLER"
    SUPER_ADMIN = "SUPER_ADMIN"


class ListingType(str, Enum):
    """Supported product listing formats."""

    FIXED_PRICE = "FIXED_PRICE"
    AUCTION = "AUCTION"
    AUCTION_WITH_BUY_NOW = "AUCTION_WITH_BUY_NOW"


class ProductStatus(str, Enum):
    """Publication lifecycle status for a product."""

    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class EmbeddingStatus(str, Enum):
    """Vector embedding synchronization status for a product."""

    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class IngestionOperation(str, Enum):
    """Operation type queued for asynchronous search ingestion."""

    CREATE = "CREATE"
    UPDATE = "UPDATE"
    DELETE = "DELETE"


class IngestionStatus(str, Enum):
    """Execution status of a background ingestion job."""

    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"

