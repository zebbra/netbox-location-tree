from netbox.plugins import PluginMenuItem

menu_items = (
    PluginMenuItem(
        link='plugins:netbox_location_tree:tree',
        link_text='Location Tree',
        permissions=['dcim.view_site'],
    ),
)
