from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import BigInteger, Date, DateTime, Enum, Float, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class OrganizationType(StrEnum):
    OURS = "ours"
    COMPETITOR = "competitor"


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(primary_key=True)
    inn: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(512))
    root_guid: Mapped[str | None] = mapped_column(String(64), index=True)
    type: Mapped[OrganizationType] = mapped_column(
        Enum(
            OrganizationType,
            name="organizationtype",
            values_callable=lambda x: [e.value for e in x],
        )
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    houses: Mapped[list["House"]] = relationship(back_populates="organization")


class House(Base):
    __tablename__ = "houses"
    __table_args__ = (UniqueConstraint("guid", name="uq_houses_guid"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    guid: Mapped[str] = mapped_column(String(64), index=True)
    address: Mapped[str] = mapped_column(String(1024))
    total_area: Mapped[float | None] = mapped_column(Float)
    organization_id: Mapped[int | None] = mapped_column(ForeignKey("organizations.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    organization: Mapped[Organization | None] = relationship(back_populates="houses")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    is_admin: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Attack(Base):
    """Detected attempt by a competitor to take over one of our houses."""

    __tablename__ = "attacks"
    __table_args__ = (
        UniqueConstraint(
            "competitor_inn", "contract_number", "house_guid",
            name="uq_attacks_contract",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    competitor_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True,
    )
    competitor_inn: Mapped[str] = mapped_column(String(16), index=True)
    competitor_name: Mapped[str | None] = mapped_column(String(512))

    contract_number: Mapped[str] = mapped_column(String(128))
    contract_date: Mapped[date | None] = mapped_column(Date)
    managed_date_start: Mapped[date | None] = mapped_column(Date)
    managed_date_end: Mapped[date | None] = mapped_column(Date)
    published_date: Mapped[date | None] = mapped_column(Date, index=True)

    house_guid: Mapped[str] = mapped_column(String(64), index=True)
    house_address: Mapped[str] = mapped_column(String(1024))

    public_url: Mapped[str | None] = mapped_column(String(512))
    detected_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)

    competitor: Mapped[Organization] = relationship()


class VotingStatus(StrEnum):
    DRAFT = "draft"
    REGISTRY_LOADED = "registry_loaded"
    BALLOTS_LOADED = "ballots_loaded"
    SUBMITTING = "submitting"
    SUBMITTED = "submitted"
    FAILED = "failed"


class Vote(StrEnum):
    NOT_VOTED = "not_voted"
    FOR = "for"
    AGAINST = "against"
    ABSTAIN = "abstain"


class Voting(Base):
    __tablename__ = "votings"

    id: Mapped[int] = mapped_column(primary_key=True)
    house_id: Mapped[int | None] = mapped_column(
        ForeignKey("houses.id", ondelete="SET NULL"), index=True,
    )
    title: Mapped[str] = mapped_column(String(512))
    voting_guid: Mapped[str | None] = mapped_column(String(64), index=True)
    total_house_area: Mapped[float | None] = mapped_column(Float)
    status: Mapped[VotingStatus] = mapped_column(
        Enum(
            VotingStatus,
            name="votingstatus",
            values_callable=lambda x: [e.value for e in x],
        ),
        default=VotingStatus.DRAFT,
    )
    error_message: Mapped[str | None] = mapped_column(String(2048))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    apartments: Mapped[list["Apartment"]] = relationship(
        back_populates="voting", cascade="all, delete-orphan",
    )


class Apartment(Base):
    __tablename__ = "apartments"

    id: Mapped[int] = mapped_column(primary_key=True)
    voting_id: Mapped[int] = mapped_column(
        ForeignKey("votings.id", ondelete="CASCADE"), index=True,
    )
    # 1-based Excel row of the source registry (header is row 1, data starts at 2).
    # Used by the scanned-ballots batch flow to match PDFs to apartments by
    # filename (see ExcelParser.get_pdf_files in PRIME_Project).
    excel_row: Mapped[int | None] = mapped_column(index=True)
    number: Mapped[str] = mapped_column(String(32))
    last_name: Mapped[str | None] = mapped_column(String(128))
    first_name: Mapped[str | None] = mapped_column(String(128))
    middle_name: Mapped[str | None] = mapped_column(String(128))
    snils: Mapped[str | None] = mapped_column(String(16))
    area: Mapped[float | None] = mapped_column(Float)
    share: Mapped[float] = mapped_column(Float, default=1.0)
    # Kept verbatim from PRIME_Project ("индивидуальная" | "совместная" | "долевая").
    # Drives rightTypeCode in the GIS ЖКХ upload payload — must not be derived on the fly.
    ownership_type: Mapped[str | None] = mapped_column(String(32))
    registration_number: Mapped[str | None] = mapped_column(String(128))
    registration_date: Mapped[str | None] = mapped_column(String(32))
    ballot_file: Mapped[str | None] = mapped_column(String(512))
    vote: Mapped[Vote] = mapped_column(
        Enum(
            Vote,
            name="vote",
            values_callable=lambda x: [e.value for e in x],
        ),
        default=Vote.NOT_VOTED,
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime)

    voting: Mapped[Voting] = relationship(back_populates="apartments")


class LicenseEntry(Base):
    """New entry in one of our licenses (e.g. house inclusion / exclusion)."""

    __tablename__ = "license_entries"
    __table_args__ = (UniqueConstraint("gis_guid", name="uq_license_entries_guid"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True,
    )
    organization_inn: Mapped[str] = mapped_column(String(16))
    organization_name: Mapped[str | None] = mapped_column(String(512))

    gis_guid: Mapped[str] = mapped_column(String(64))
    entry_type_code: Mapped[str] = mapped_column(String(64))
    entry_type_name: Mapped[str | None] = mapped_column(String(256))
    publish_date: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    house_address: Mapped[str | None] = mapped_column(String(1024))
    is_actual: Mapped[bool] = mapped_column(default=True)
    public_url: Mapped[str | None] = mapped_column(String(512))
    detected_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)

    organization: Mapped[Organization] = relationship()
