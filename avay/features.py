import sqlalchemy as sa

from . import db

PILOT_FLAGS = {
    "purchase_claims": "دریافت شناسه خرید در تلگرام",
    "announcements": "نمایش اطلاعیه‌های تلگرام",
}


def enabled(connection, name):
    if name not in PILOT_FLAGS:
        raise ValueError("گزینه نامعتبر است.")
    value = connection.scalar(
        sa.select(db.feature_flags.c.enabled).where(db.feature_flags.c.name == name)
    )
    return True if value is None else value


def save(connection, name, value, admin_id):
    if name not in PILOT_FLAGS:
        raise ValueError("گزینه نامعتبر است.")
    connection.execute(
        db.insert(connection, db.feature_flags)
        .values(
            name=name,
            enabled=value,
        )
        .on_conflict_do_update(index_elements=["name"], set_={"enabled": value})
    )
    db.record_audit(
        connection, admin_id, "feature_flag_changed", name, {"enabled": value}
    )
