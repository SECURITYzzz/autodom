from datetime import date, datetime
from typing import Any

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database.models import Attack, LicenseEntry, Organization, OrganizationType
from core.gis_jkh import GisPublicApi
from core.gis_jkh.entry_types import fetch_entry_type_mapping
from core.gis_jkh.exceptions import GisUnavailableError
from core.gis_jkh.utils import safe_get


def _parse_ru_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%d.%m.%Y").date()
    except ValueError:
        return None


def _parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        if "T" in value:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
        for fmt in ("%Y-%m-%d %H:%M:%S", "%d.%m.%Y %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(value, fmt)
            except ValueError:
                continue
    except Exception:
        pass
    return None


class MonitoringService:
    def __init__(self, session: AsyncSession, api: GisPublicApi) -> None:
        self._session = session
        self._api = api

    async def scan_all(self) -> tuple[list[Attack], list[LicenseEntry]]:
        """Run a full monitoring cycle. Returns newly detected attacks and license entries."""
        our_orgs = await self._get_orgs(OrganizationType.OURS)
        competitors = await self._get_orgs(OrganizationType.COMPETITOR)

        if not our_orgs:
            logger.info("No 'ours' organizations — skipping scan")
            return [], []

        our_addresses = await self._collect_our_addresses(our_orgs)
        logger.info(f"Scanning {len(our_orgs)} our orgs and {len(competitors)} competitors")

        new_entries = await self._scan_our_orgs(our_orgs)
        new_attacks = await self._scan_competitors(competitors, our_addresses)

        await self._session.commit()
        logger.info(f"Scan finished | new attacks={len(new_attacks)} new entries={len(new_entries)}")
        return new_attacks, new_entries

    async def _get_orgs(self, org_type: OrganizationType) -> list[Organization]:
        result = await self._session.execute(
            select(Organization).where(Organization.type == org_type)
        )
        return list(result.scalars().all())

    async def _collect_our_addresses(self, our_orgs: list[Organization]) -> set[str]:
        addresses: set[str] = set()
        for org in our_orgs:
            root_guid = await self._ensure_root_guid(org)
            if not root_guid:
                continue
            licenses = await self._api.search_licenses(root_guid)
            for lic in licenses:
                license_guid = lic.get("guid")
                if license_guid:
                    addresses.update(await self._api.search_houses_by_license(license_guid))
        return addresses

    async def _ensure_root_guid(self, org: Organization) -> str | None:
        if org.root_guid:
            return org.root_guid
        summary = await self._api.search_organization_by_inn(org.inn)
        if not summary:
            logger.warning(f"Organization not found in ГИС ЖКХ | inn={org.inn}")
            return None
        org.root_guid = summary.root_guid
        org.name = summary.name
        return summary.root_guid

    async def _scan_our_orgs(self, our_orgs: list[Organization]) -> list[LicenseEntry]:
        existing_guids = await self._existing_entry_guids()
        raw_type_mapping = await fetch_entry_type_mapping(self._api.client)
        # Match OpenJKHParser.format_license_entries second-pass normalisation:
        # mapping keys are stripped of underscores and upper-cased at lookup time.
        type_mapping = {
            k.replace("_", "").upper(): v for k, v in raw_type_mapping.items()
        }

        new_entries: list[LicenseEntry] = []
        for org in our_orgs:
            root_guid = await self._ensure_root_guid(org)
            if not root_guid:
                continue

            licenses = await self._api.search_licenses(root_guid)
            for lic in licenses:
                license_guid = lic.get("guid")
                if not license_guid:
                    continue

                for raw in await self._api.search_license_entries(license_guid):
                    entry = self._build_entry(raw, org, type_mapping, existing_guids)
                    if entry:
                        self._session.add(entry)
                        new_entries.append(entry)
                        existing_guids.add(entry.gis_guid)

        return new_entries

    async def _scan_competitors(
        self, competitors: list[Organization], our_addresses: set[str],
    ) -> list[Attack]:
        existing = await self._existing_attack_keys()
        new_attacks: list[Attack] = []

        for competitor in competitors:
            root_guid = await self._ensure_root_guid(competitor)
            if not root_guid:
                continue

            try:
                houses = await self._api.search_houses_by_org(root_guid)
            except GisUnavailableError:
                raise
            except Exception as exc:
                logger.error(f"Failed to fetch competitor houses | inn={competitor.inn} | {exc}")
                continue

            public_guid = await self._api.search_guid_by_inn(competitor.inn)
            public_url = self._api.organization_public_url(public_guid) if public_guid else None

            for raw in houses:
                if safe_get(raw, "fiasHouseAddress", "formattedAddress") not in our_addresses:
                    continue
                attack = self._build_attack(raw, competitor, public_url, existing)
                if attack:
                    self._session.add(attack)
                    new_attacks.append(attack)
                    existing.add((attack.competitor_inn, attack.contract_number, attack.house_guid))

        return new_attacks

    def _build_attack(
        self,
        raw: dict[str, Any],
        competitor: Organization,
        public_url: str | None,
        existing: set[tuple[str, str, str]],
    ) -> Attack | None:
        contract_number = safe_get(raw, "agreement", "number")
        house_guid = raw.get("houseHMGuid")
        if not contract_number or not house_guid:
            return None

        key = (competitor.inn, contract_number, house_guid)
        if key in existing:
            return None

        return Attack(
            competitor_id=competitor.id,
            competitor_inn=competitor.inn,
            competitor_name=competitor.name,
            contract_number=contract_number,
            contract_date=_parse_ru_date(raw.get("documentDate")),
            managed_date_start=_parse_ru_date(raw.get("managedDateStart")),
            managed_date_end=_parse_ru_date(raw.get("managedDateEnd") or raw.get("managedDateStart")),
            published_date=_parse_ru_date(raw.get("publishedDate")),
            house_guid=house_guid,
            house_address=safe_get(raw, "fiasHouseAddress", "formattedAddress", default=""),
            public_url=public_url,
        )

    def _build_entry(
        self,
        raw: dict[str, Any],
        org: Organization,
        type_mapping: dict[str, str],
        existing_guids: set[str],
    ) -> LicenseEntry | None:
        gis_guid = raw.get("guid")
        entry_type = raw.get("entryType", "UNKNOWN")
        if not gis_guid or entry_type == "UNKNOWN":
            return None
        if gis_guid in existing_guids:
            return None

        type_key = entry_type.replace("_", "").upper()
        # Fallback matches GIS_JKH.py:461-463 — source falls back to the
        # underscore-stripped code, not the raw entryType string.
        type_name = type_mapping.get(type_key, entry_type.replace("_", ""))

        return LicenseEntry(
            organization_id=org.id,
            organization_inn=org.inn,
            organization_name=org.name,
            gis_guid=gis_guid,
            entry_type_code=entry_type,
            entry_type_name=type_name,
            publish_date=_parse_iso_datetime(raw.get("publishDate")),
            house_address=raw.get("formattedHouseAddress"),
            is_actual=bool(raw.get("actual", False)),
            public_url=self._api.license_entry_public_url(entry_type, gis_guid),
        )

    async def _existing_entry_guids(self) -> set[str]:
        result = await self._session.execute(select(LicenseEntry.gis_guid))
        return set(result.scalars().all())

    async def _existing_attack_keys(self) -> set[tuple[str, str, str]]:
        result = await self._session.execute(
            select(Attack.competitor_inn, Attack.contract_number, Attack.house_guid)
        )
        return {tuple(row) for row in result.all()}
