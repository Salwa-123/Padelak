# Import every model here so Alembic can see all tables.
from app.models.club import Club, Court
from app.models.coach import CoachAvailability, CoachProfile, CoachSession, CoachSessionSlot
from app.models.partners import (
    GameMode,
    GameStatus,
    Invitation,
    InvitationStatus,
    MatchPost,
    MatchPostPlayer,
    PartnerCategory,
)
from app.models.review import Review, ReviewTarget
from app.models.tournament import (
    RatingChange,
    TeamStatus,
    Tournament,
    TournamentCategory,
    TournamentEntryPlayer,
    TournamentStatus,
    TournamentTeam,
)
from app.models.page_media import MediaKind, Page, PageMedia
from app.models.payment import (
    Order,
    OrderItem,
    OrderItemKind,
    OrderItemStatus,
    OrderStatus,
    Payment,
    PaymentMethod,
    PaymentStatus,
    Refund,
    ShippingStatus,
)
from app.models.reservation import Reservation, ReservationSlot, ReservationStatus
from app.models.shop import CartItem, Product, ProductCategory, ProductImage, ProductVariant
from app.models.user import Gender, Role, User

__all__ = [
    "RatingChange",
    "TeamStatus",
    "Tournament",
    "TournamentCategory",
    "TournamentEntryPlayer",
    "TournamentStatus",
    "TournamentTeam",
    "GameMode",
    "GameStatus",
    "Invitation",
    "InvitationStatus",
    "MatchPost",
    "MatchPostPlayer",
    "PartnerCategory",
    "CoachAvailability",
    "CoachProfile",
    "CoachSession",
    "CoachSessionSlot",
    "Review",
    "ReviewTarget",
    "CartItem",
    "Product",
    "ProductCategory",
    "ProductImage",
    "ProductVariant",
    "ShippingStatus",
    "Club",
    "Court",
    "Gender",
    "MediaKind",
    "Order",
    "OrderItem",
    "OrderItemKind",
    "OrderItemStatus",
    "OrderStatus",
    "Page",
    "PageMedia",
    "Payment",
    "PaymentMethod",
    "PaymentStatus",
    "Refund",
    "Reservation",
    "ReservationSlot",
    "ReservationStatus",
    "Role",
    "User",
]
