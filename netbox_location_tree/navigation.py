import logging

from netbox.plugins import PluginMenuItem, get_plugin_config

logger = logging.getLogger(__name__)

LINK = 'plugins:netbox_location_tree:tree'
LABEL = 'Location Tree'
PERMISSIONS = ['dcim.view_site']


def add_to_organization_menu():
    """Append the tree to Organization › Sites, after Locations.

    NetBox has no API for this, so it patches the core menu and returns False if its layout is not as
    expected; the item then goes to the Plugins menu instead.
    """
    try:
        from netbox.navigation import MenuItem
        from netbox.navigation.menu import ORGANIZATION_MENU

        group = next(g for g in ORGANIZATION_MENU.groups if any(i.link == 'dcim:location_list' for i in g.items))
        if not any(i.link == LINK for i in group.items):
            group.items = (*group.items, MenuItem(link=LINK, link_text=LABEL, permissions=PERMISSIONS))
        return True
    except Exception:  # noqa: BLE001  any change in the core menu
        logger.warning('Organization menu not found, Location Tree goes to the Plugins menu')
        return False


if get_plugin_config('netbox_location_tree', 'organization_menu') and add_to_organization_menu():
    menu_items = ()
else:
    menu_items = (PluginMenuItem(link=LINK, link_text=LABEL, permissions=PERMISSIONS),)
