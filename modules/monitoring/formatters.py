from core.database.models import Attack, LicenseEntry


def format_attacks_message(attacks: list[Attack]) -> str:
    lines = [f"⚠️ New competitor attacks detected [{len(attacks)}]:", ""]
    for a in attacks:
        date_part = a.published_date.strftime("%d.%m.%Y") if a.published_date else "—"
        lines.append(f"• {a.house_address} | {a.competitor_name or a.competitor_inn} | {date_part}")
    return "\n".join(lines)


def format_entries_message(entries: list[LicenseEntry]) -> str:
    lines = [f"❗️ New license entries for our organizations [{len(entries)}]:", ""]
    for e in entries:
        date_part = e.publish_date.strftime("%d.%m.%Y %H:%M") if e.publish_date else "—"
        type_part = e.entry_type_name or e.entry_type_code
        addr = e.house_address or "—"
        lines.append(f"• {addr} | {type_part} | {date_part}")
    return "\n".join(lines)
