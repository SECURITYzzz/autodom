from dataclasses import dataclass

from loguru import logger

from core.gis_jkh.client import GisClient
from core.gis_jkh.utils import safe_get


@dataclass(frozen=True, slots=True)
class OrganizationSummary:
    name: str
    root_guid: str


class GisPublicApi:
    """Read-only ГИС ЖКХ API — organizations, licenses, houses, license entries.

    Wraps GisClient with domain-specific methods. Does not require authentication.
    """

    BASE = "https://dom.gosuslugi.ru"

    def __init__(self, client: GisClient) -> None:
        self._client = client

    @property
    def client(self) -> GisClient:
        return self._client

    async def search_organization_by_inn(self, inn: str) -> OrganizationSummary | None:
        url = (
            f"{self.BASE}/organizationregistry/api/rest/services/organizationregistrysearch/search"
            f"?text={inn}&orgTypes=B&orgTypes=L&from=0&max=11"
        )
        data = await self._client.fetch_json("GET", url)
        if not data:
            return None

        name = safe_get(data, "results", 0, "shortName")
        root_guid = safe_get(data, "results", 0, "rootEntityGuid")
        if not (name and root_guid):
            return None
        return OrganizationSummary(name=name, root_guid=root_guid)

    async def search_guid_by_inn(self, inn: str) -> str | None:
        """Public ГИС ЖКХ organization-profile GUID (for building public URLs)."""
        url = f"{self.BASE}/ppa/api/rest/services/ppa/public/organizations/searchByOrg"
        params = {"pageIndex": 1, "elementsPerPage": 1000000}
        payload = {
            "inn": inn,
            "organizationRoleList": [],
            "factualAddress": {k: None for k in (
                "area", "city", "region", "settlement", "street",
                "planningStructureElement", "house", "houseNumber",
                "buildingNumber", "structNumber",
            )},
            "organizationStatuses": {"coll": ["REGISTERED"], "operand": "OR"},
            "okopfList": [],
            "roleStatuses": ["APPROVED"],
            "onlyHeadOrganization": True,
        }
        data = await self._client.fetch_json("POST", url, params=params, json=payload)
        return safe_get(data, "organizationSummaryWithNsiList", 0, "guid")

    async def search_houses_by_org(self, root_guid: str) -> list[dict]:
        """Matches OpenJKHParser.search_houses_by_org (Monitoring JKH).

        Source returns `response.json()` as-is; the live payload is a list
        of house dicts (caller iterates it directly). Port mirrors that:
        pass the JSON through unchanged, only coercing None into an empty
        list so downstream iteration stays safe.
        """
        url = f"{self.BASE}/licenses/api/rest/services/public/house/search-by-org"
        payload = {
            "period": {"from": None, "to": None},
            "organizationRootGuid": root_guid,
            "archived": False,
            "managementPeriod": "ALL_HOUSE",
            "fullAddressSearchCriteria": {},
            "pageIndex": 1,
            "elementsPerPage": 1000000,
        }
        data = await self._client.fetch_json("POST", url, json=payload)
        if data is None:
            logger.error(f"Failed to fetch houses | root_guid={root_guid}")
            return []
        return data

    async def search_licenses(self, root_guid: str) -> list[dict]:
        url = f"{self.BASE}/rls/api/rest/services/license/public/search"
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json",
            "Origin": self.BASE,
            "Referer": f"{self.BASE}/",
        }
        payload = {
            "pageIndex": 1,
            "elementsPerPage": 1000000,
            "licenseeOrgRootGuid": root_guid,
            "licenseStartDateFrom": None,
            "licenseStartDateTo": None,
            "licenseNumber": None,
            "licenseStatuses": [],
            "address": None,
            "houseStatuses": [],
            "licenseExpirationDateFrom": None,
            "licenseExpirationDateTo": None,
            "licenseTerminationDateFrom": None,
            "licenseTerminationDateTo": None,
            "licenseCancelingDateFrom": None,
            "licenseCancelingDateTo": None,
        }
        data = await self._client.fetch_json("POST", url, headers=headers, json=payload)
        if data is None:
            logger.error(f"Failed to fetch licenses | root_guid={root_guid}")
            return []
        return data.get("items", [])

    async def search_houses_by_license(self, license_guid: str) -> list[str]:
        """Returns a list of formatted addresses of houses under the given license."""
        url = f"{self.BASE}/rls/api/rest/services/license/public/house/search"
        payload = {
            "pageIndex": 1,
            "elementsPerPage": 1000000,
            "licenseGuid": license_guid,
            "houseStatuses": [],
            "houseAuthorityPeriodStatuses": [],
        }
        data = await self._client.fetch_json("POST", url, json=payload)
        if data is None:
            return []
        houses = data.get("items", [])
        return [
            addr for addr in (safe_get(h, "address", "formattedAddress") for h in houses)
            if addr
        ]

    async def search_license_entries(self, license_guid: str) -> list[dict]:
        url = f"{self.BASE}/rls/api/rest/services/license/public/entry/search"
        payload = {
            "pageIndex": 1,
            "elementsPerPage": 1000000,
            "licenseGuid": license_guid,
            "entryTypes": [],
            "actualOnly": False,
        }
        data = await self._client.fetch_json("POST", url, json=payload)
        if data is None:
            return []
        return data.get("items", [])

    def organization_public_url(self, guid: str) -> str:
        return f"{self.BASE}/#!/organizationView/{guid}"

    def license_entry_public_url(self, entry_type: str, guid: str) -> str:
        return f"{self.BASE}/#!/rls-public/license-entry-view/{entry_type}/{guid}"
