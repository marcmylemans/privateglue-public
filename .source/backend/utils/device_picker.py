"""The "Used on devices" / "Linked devices" box on the credential and note forms.

The form lists only the devices already linked, ticked. A search box under them asks
``/devices/lookup`` and shows matching devices as tick boxes; with nothing typed it shows
the first LOOKUP_LIMIT devices by name, so a small install sees every device at once.
Listing every device on the form made it several megabytes on an install with thousands.

    all_devices = device_choices(linked_ids)
"""
from backend.extensions import db
from backend.models.devices import Device

#: How many devices the search box shows at once.
LOOKUP_LIMIT = 50


def _ids(values):
    out = []
    for value in values or []:
        try:
            out.append(int(value))
        except (TypeError, ValueError):
            continue
    return out


def device_choices(selected_ids=None):
    """The linked devices, by name, to show ticked on the form."""
    ids = _ids(selected_ids)
    if not ids:
        return []
    return (Device.query.filter(Device.id.in_(ids))
            .order_by(db.func.lower(Device.hostname), Device.id).all())
